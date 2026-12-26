"""One ingestion run for one source."""

import hashlib
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from srebuddy import search_index, store
from srebuddy.clients import embeddings
from srebuddy.config import INDEX_NAME, MAX_DELETE_SHARE
from srebuddy.ingest.extract import extract
from srebuddy.ingest.folder import fetch, list_changes, make_upsert
from srebuddy.ingest.split import split
from srebuddy.models import Change, Document, make_document_id
from srebuddy.secrets_scan import find_secrets, remove_secrets


class RunStopped(Exception):
    """The run changed nothing, because a person has to look at something first."""


@dataclass
class Report:
    """The paths of the documents, by what happened to them. Blocked and failed ones include the reason."""

    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


async def run(source_type: str, folder: Path, confirm_deletions: bool = False, rebuild: bool = False) -> Report:
    """Load what changed in the folder, or every document if `rebuild` is set."""
    run_id = str(uuid.uuid4())
    await search_index.ensure_index()
    await store.take_lock(source_type, run_id)
    try:
        return await load(source_type, folder, run_id, confirm_deletions, rebuild)
    finally:
        await store.release_lock(source_type, run_id)


async def load(source_type: str, folder: Path, run_id: str, confirm_deletions: bool, rebuild: bool) -> Report:
    """The run itself, while it holds the lock."""
    known = await store.list_documents(source_type)
    all_files = list_changes(folder, source_type, {})
    if not all_files:
        raise RunStopped("The source is empty. Nothing was changed.")

    changes = list_changes(folder, source_type, known)
    deletions = [change for change in changes if change.kind == "delete"]
    unknown = {}
    if rebuild:
        changes = all_files + deletions
        unknown = await find_unknown_documents(source_type, all_files, known)
    else:
        changes = add_retries(changes, known, folder, source_type)
    if not confirm_deletions:
        new_files = [change for change in all_files if change.path not in known]
        new_hashes = [make_hash(fetch(folder, change)) for change in new_files]
        stop_if_too_many_deletions(deletions, unknown, known, new_hashes)

    report = Report()
    for change in changes:  # one after the other, simple and gentle on the limits
        await store.renew_lock(source_type, run_id)
        old = known.get(change.path)
        try:
            await process(change, old, source_type, folder, rebuild, report)
        except store.RunActive:
            raise  # someone else has the lock: stop at once
        except Exception as error:  # noqa: BLE001 - one bad document must not stop the run
            await save_failure(change, old, source_type, error, report)
    for document_id, last_chunk in unknown.items():
        await search_index.delete_chunks(document_id, 0, last_chunk)

    report_untouched_documents(changes, known, report)
    await store.save_checkpoint(source_type, "")  # a folder has no position to remember, only the time
    return report


async def process(
    change: Change, old: dict | None, source_type: str, folder: Path, rebuild: bool, report: Report
) -> None:
    """Bring the index and the state up to date for one document."""
    document_id = make_document_id(source_type, change.native_id)
    old_chunk_count = old["chunk_count"] if old else 0

    if change.kind == "delete":
        await search_index.delete_chunks(document_id, 0, old_chunk_count - 1)
        await store.delete_document(source_type, document_id)
        report.deleted.append(change.path)
        return

    content = fetch(folder, change)
    item = make_item(change, source_type)
    item["hash"] = make_hash(content)
    same_content = old is not None and old["hash"] == item["hash"]
    if same_content and old["state"] in ("indexed", "blocked") and not rebuild:
        report.unchanged.append(change.path)
        return
    if old and old["approval"] and old["approval"]["hash"] == item["hash"]:
        item["approval"] = old["approval"]

    document = await extract(content, change)
    secret_kinds = find_secret_kinds(document)
    if secret_kinds and not item["approval"]:
        await search_index.delete_chunks(document_id, 0, old_chunk_count - 1)
        item["state"] = "blocked"
        item["error"] = secret_kinds
        await store.save_document(item)
        report.blocked.append(f"{change.path} ({secret_kinds})")  # the kind of secret, never the value
        return

    chunks = split(document, change, source_type)
    vectors = await embeddings.aembed_documents([chunk.content for chunk in chunks])
    for chunk, vector in zip(chunks, vectors, strict=True):
        chunk.content_vector = vector
    # Upload before deleting, so that a document never disappears while it is being updated
    await search_index.upload(chunks)
    await search_index.delete_chunks(document_id, len(chunks), old_chunk_count - 1)  # left from a longer version

    item["state"] = "indexed"
    item["chunk_count"] = len(chunks)
    item["indexed_at"] = store.now().isoformat()
    await store.save_document(item)
    if old:
        report.changed.append(change.path)
    else:
        report.added.append(change.path)


# --- finding out what to do ---


def add_retries(changes: list[Change], known: dict[str, dict], folder: Path, source_type: str) -> list[Change]:
    """The changes, after the documents that failed before or were approved since the last run."""
    listed_paths = [change.path for change in changes]
    retries = []
    for path, item in known.items():
        if item["state"] in ("failed", "pending") and path not in listed_paths:
            retries.append(make_upsert(folder, source_type, path))
    return retries + changes


async def find_unknown_documents(source_type: str, all_files: list[Change], known: dict[str, dict]) -> dict[str, int]:
    """Documents in the index with neither a file nor a saved state, and their highest chunk number."""
    native_ids = [change.native_id for change in all_files]
    native_ids += [item["native_id"] for item in known.values()]
    expected_ids = [make_document_id(source_type, native_id) for native_id in native_ids]
    indexed = await search_index.list_document_ids(source_type)
    return {document_id: last for document_id, last in indexed.items() if document_id not in expected_ids}


def stop_if_too_many_deletions(
    deletions: list[Change], unknown: dict[str, int], known: dict[str, dict], new_hashes: list[str]
) -> None:
    """Raise RunStopped if more than MAX_DELETE_SHARE of the indexed documents would disappear."""
    gone = [f"unknown document {document_id}" for document_id in unknown]
    for change in deletions:
        item = known[change.path]
        was_moved = item["hash"] in new_hashes
        if item["chunk_count"] > 0 and not was_moved:
            gone.append(change.path)

    indexed_count = len(unknown)
    for item in known.values():
        if item["chunk_count"] > 0:
            indexed_count += 1

    if len(gone) > MAX_DELETE_SHARE * indexed_count:
        paths = "\n  ".join(gone)
        raise RunStopped(
            f"This run would delete these documents:\n  {paths}\n"
            "Nothing was changed. Check them, then run again with --confirm-deletions"
        )


# --- helpers ---


def make_hash(content: bytes) -> str:
    """The SHA-256 of a file's content."""
    return hashlib.sha256(content).hexdigest()


def make_item(change: Change, source_type: str) -> dict:
    """The state of a document before anything is known about its content."""
    document_id = make_document_id(source_type, change.native_id)
    return {
        "id": f"doc-{document_id}",
        "source_type": source_type,
        "index_name": INDEX_NAME,
        "native_id": change.native_id,
        "path": change.path,
        "url": change.url,
        "modified": change.modified,
        "metadata": change.metadata,
        "hash": "",
        "chunk_count": 0,
        "state": "pending",
        "error": "",
        "indexed_at": "",
        "approval": None,
    }


def find_secret_kinds(document: Document) -> str:
    """The kinds of secrets in a document, such as "GitHub token, JWT", or "" if there are none."""
    texts = [document.title]
    for section in document.sections:
        texts.append(section.heading)
        texts.append(section.text)
    kinds = {name for name, _, _ in find_secrets("\n".join(texts))}
    return ", ".join(sorted(kinds))


async def save_failure(change: Change, old: dict | None, source_type: str, error: Exception, report: Report) -> None:
    """Remember a failed document, so that the next run tries it again."""
    message, _ = remove_secrets(f"{type(error).__name__}: {error}")  # some errors quote the document
    item = make_item(change, source_type)
    if old:
        # The older version is still in the index
        for name in ("hash", "chunk_count", "indexed_at", "approval"):
            item[name] = old[name]
    item["state"] = "failed"
    item["error"] = message[:200]
    await store.save_document(item)
    report.failed.append(f"{change.path} ({item['error']})")


def report_untouched_documents(changes: list[Change], known: dict[str, dict], report: Report) -> None:
    """Add the documents that this run didn't touch to the report."""
    changed_paths = [change.path for change in changes]
    for path, item in known.items():
        if path in changed_paths:
            continue
        if item["state"] == "blocked":  # listed in every report until someone approves or fixes it
            report.blocked.append(f"{path} ({item['error']})")
        else:
            report.unchanged.append(path)
