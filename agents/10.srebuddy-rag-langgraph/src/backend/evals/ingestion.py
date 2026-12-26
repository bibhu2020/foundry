"""Ingestion check: changes a copy of some sample documents, and looks at what the real index holds afterwards.

The changes are in data/_eval/ingestion_cases.jsonl. The check has its own source type, "check",
so it may run on any branch. Run it with: python -m evals.ingestion
"""

import asyncio
import json
import random
import shutil
import string
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from srebuddy import store
from srebuddy.clients import close_all, search
from srebuddy.config import DATA_DIR
from srebuddy.ingest import pipeline
from srebuddy.search_index import CHUNK_FIELDS

SOURCE_TYPE = "check"
WAIT_SECONDS = 30  # new entries can take a few seconds to show up in the index
SETTLE_SECONDS = 2  # just after an upload, searches switch between the old and the new version for a moment


@dataclass
class Result:
    """What a case left behind."""

    path: str  # the document that the case changes
    new_path: str  # its new path, if the case renames it
    secret: str  # the made-up secret, if the case inserts one
    report: pipeline.Report
    stop_message: str  # why the run stopped, or ""
    states_before: dict[str, dict]
    states: dict[str, dict]
    entries_before: list[dict]
    entries: list[dict]  # what the index holds now


def find_entries(result: Result, path: str) -> list[dict]:
    """The index entries of one document."""
    return [entry for entry in result.entries if entry["url"] == f"/api/documents/{SOURCE_TYPE}/{path}"]


def find_text(result: Result) -> str:
    """All text that the index holds for the changed document."""
    return "\n".join(entry["content"] for entry in find_entries(result, result.path))


# --- one check for each case ---


def check_added(result: Result) -> bool:
    return result.report.added == [result.path] and len(find_entries(result, result.path)) > 0


def check_unchanged(result: Result) -> bool:
    same_state = result.states == result.states_before  # also the time when each document was indexed
    return result.path in result.report.unchanged and same_state and result.entries == result.entries_before


def check_edited(result: Result) -> bool:
    text = find_text(result)
    return "7 seconds" in text and "5 seconds" not in text


def check_shortened(result: Result) -> bool:
    text = find_text(result)
    numbers = [entry["chunk_number"] for entry in find_entries(result, result.path)]
    no_leftovers = sorted(numbers) == list(range(result.states[result.path]["chunk_count"]))
    return "Steps" in text and "Do not" not in text and no_leftovers


def check_renamed(result: Result) -> bool:
    new_entries = find_entries(result, result.new_path)
    old_entries = find_entries(result, result.path)
    return len(new_entries) > 0 and old_entries == [] and result.stop_message == ""


def check_deleted(result: Result) -> bool:
    return result.report.deleted == [result.path] and find_entries(result, result.path) == []


def check_deprecated(result: Result) -> bool:
    entries = find_entries(result, result.path)
    return len(entries) > 0 and not any(entry["is_active"] for entry in entries)


def check_image_replaced(result: Result) -> bool:
    text = find_text(result).lower()
    entries = find_entries(result, result.path)
    all_generated = all(entry["is_generated"] for entry in entries)
    return "market analyst" in text and "half" not in text and all_generated  # "Half-open" is in the old image


def check_placeholder(result: Result) -> bool:
    return "Bearer $HF_TOKEN" in find_text(result) and result.report.blocked == []


def check_blocked(result: Result) -> bool:
    everything = f"{result.report} {result.states} {result.entries}"
    is_blocked = result.states[result.path]["state"] == "blocked"
    # The report gives the path and the kinds of secret. "Token: ..." matches more than one kind
    is_reported = len(result.report.blocked) == 1 and result.report.blocked[0].startswith(
        f"{result.path} (GitHub token"
    )
    is_removed = find_entries(result, result.path) == []
    return is_blocked and is_reported and is_removed and result.secret not in everything


def check_stopped(result: Result) -> bool:
    nothing_changed = result.states == result.states_before and result.entries == result.entries_before
    return "--confirm-deletions" in result.stop_message and nothing_changed


CHECKS = {
    "I01": check_added,
    "I02": check_unchanged,
    "I03": check_edited,
    "I04": check_shortened,
    "I05": check_renamed,
    "I06": check_deleted,
    "I07": check_deprecated,
    "I08": check_image_replaced,
    "I09": check_placeholder,
    "I10": check_blocked,
    "I11": check_stopped,
}


# --- the changes ---


def change_files(case: dict, folder: Path) -> str:
    """Change the files as the case says. Returns the made-up secret, or "" if there is none."""
    if case["change"] == "delete_many":
        files = [file for file in folder.rglob("*") if file.is_file()]
        for file in files[: len(files) // 2]:
            file.unlink()
        return ""

    file = folder / case["file"]
    if case["change"] == "add":
        shutil.copy(DATA_DIR / case["file"], file)
    elif case["change"] == "edit":
        text = file.read_text()
        if case["find"] not in text:
            raise ValueError(f"{case['id']}: the text to replace isn't in {case['file']}")
        file.write_text(text.replace(case["find"], case["replace"]))
    elif case["change"] == "shorten":
        kept_text = file.read_text().split(case["keep_until"])[0]
        file.write_text(kept_text)
    elif case["change"] == "rename":
        file.rename(folder / case["to"])
    elif case["change"] == "delete":
        file.unlink()
    elif case["change"] == "replace_image":
        shutil.copy(DATA_DIR / case["with_file"], file)
    elif case["change"] == "insert_fake_secret":
        secret = "ghp_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))
        file.write_text(f"{file.read_text()}\nToken: {secret}\n")
        return secret
    elif case["change"] not in ("unchanged", "placeholder"):
        raise ValueError(f"{case['id']}: unknown change {case['change']}")
    return ""


def copy_samples(cases: list[dict], folder: Path) -> None:
    """Copy the documents that the cases start with."""
    new_files = [case["file"] for case in cases if case["change"] == "add"]
    for case in cases:
        if "file" not in case:
            continue
        copy = folder / case["file"]
        copy.parent.mkdir(parents=True, exist_ok=True)
        if case["file"] not in new_files:
            shutil.copy(DATA_DIR / case["file"], copy)


# --- running the cases ---


async def read_entries() -> list[dict]:
    """All index entries of the check, in a fixed order."""
    results = await search.search("*", filter=f"source_type eq '{SOURCE_TYPE}'", select=CHUNK_FIELDS)
    entries = []
    async for entry in results:
        entries.append({name: entry[name] for name in CHUNK_FIELDS})
    return sorted(entries, key=lambda entry: entry["id"])


async def run_case(case: dict, folder: Path) -> bool:
    """Make the change, run the pipeline, and check the result."""
    entries_before = await read_entries()
    states_before = await store.list_documents(SOURCE_TYPE)
    secret = change_files(case, folder)
    report = pipeline.Report()
    stop_message = ""
    try:
        report = await pipeline.run(SOURCE_TYPE, folder)
    except pipeline.RunStopped as message:
        stop_message = str(message)
    await asyncio.sleep(SETTLE_SECONDS)

    result = Result(
        path=case.get("file", ""),
        new_path=case.get("to", ""),
        secret=secret,
        report=report,
        stop_message=stop_message,
        states_before=states_before,
        states=await store.list_documents(SOURCE_TYPE),
        entries_before=entries_before,
        entries=await read_entries(),
    )
    expected_count = sum(state["chunk_count"] for state in result.states.values())
    check = CHECKS[case["id"]]
    end = time.monotonic() + WAIT_SECONDS
    while len(result.entries) != expected_count or not check(result):
        if time.monotonic() > end:
            print(f"  {report} {stop_message}")
            return False
        await asyncio.sleep(1)
        result.entries = await read_entries()
    return True


async def run_cases(cases: list[dict], folder: Path) -> list[bool]:
    """Run the cases in order, because each one builds on those before it. Returns whether each one passed."""
    copy_samples(cases, folder)
    await pipeline.run(SOURCE_TYPE, folder)
    await asyncio.sleep(SETTLE_SECONDS)
    results = []
    for case in cases:
        passed = await run_case(case, folder)
        results.append(passed)
        if passed:
            print(f"PASSED  {case['id']} {case['change']}")
        else:
            print(f"FAILED  {case['id']} {case['change']}. Expected: {case['expected']}")
    return results


async def clean_up() -> None:
    """Delete all index entries and state items of the check."""
    items = store.ingestion.query_items("SELECT c.id FROM c", partition_key=SOURCE_TYPE)
    ids = [item["id"] async for item in items]
    for id in ids:
        await store.ingestion.delete_item(id, partition_key=SOURCE_TYPE)

    # The last entries may not show up at once, so look until there were none twice in a row
    empty_reads = 0
    end = time.monotonic() + WAIT_SECONDS
    while empty_reads < 2 and time.monotonic() < end:
        await asyncio.sleep(3)
        entries = await read_entries()
        if entries:
            await search.delete_documents([{"id": entry["id"]} for entry in entries])
            empty_reads = 0
        else:
            empty_reads += 1
    print(f"Cleaned up. Entries of the check that are left in the index: {len(await read_entries())}")


async def check_ingestion() -> list[bool]:
    """Run the whole check and clean up. Returns whether each case passed."""
    lines = (DATA_DIR / "_eval" / "ingestion_cases.jsonl").read_text().splitlines()
    cases = [json.loads(line) for line in lines]
    with tempfile.TemporaryDirectory() as folder:
        try:
            return await run_cases(cases, Path(folder))
        finally:
            await clean_up()


async def main() -> int:
    """Run the check. Returns the exit code."""
    try:
        results = await check_ingestion()
    finally:
        await close_all()
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
