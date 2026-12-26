"""Command line for ingestion.

python -m srebuddy.ingest wiki|sharepoint [--confirm-deletions] [--rebuild]
python -m srebuddy.ingest --rebuild-index
python -m srebuddy.ingest approve wiki|sharepoint <path>
"""

import argparse
import asyncio
import sys

from srebuddy import search_index, store
from srebuddy.clients import close_all
from srebuddy.config import DATA_DIR, SOURCES, git
from srebuddy.ingest import pipeline


async def approve(source_type: str, path: str) -> int:
    """Approve the blocked version of a document. Returns the exit code."""
    documents = await store.list_documents(source_type)
    item = documents.get(path)
    if not item or item["state"] != "blocked":
        print(f"{path} isn't blocked.")
        return 1
    item["approval"] = {"hash": item["hash"], "by": store.local_user_id(), "at": store.now().isoformat()}
    item["state"] = "pending"  # the next run loads it
    await store.save_document(item)
    print(f"Approved. To load it, run: python -m srebuddy.ingest {source_type}")
    return 0


async def load(source_type: str, confirm_deletions: bool, rebuild: bool) -> int:
    """Load one source and print the report. Returns the exit code."""
    try:
        report = await pipeline.run(source_type, DATA_DIR / source_type, confirm_deletions, rebuild)
    except pipeline.RunStopped as message:
        print(f"{source_type}: {message}")
        return 1
    except store.RunActive:
        print(f"{source_type}: another run is active. Try again when it has finished.")
        return 1

    print(
        f"{source_type}: {len(report.added)} added, {len(report.changed)} changed, "
        f"{len(report.unchanged)} unchanged, {len(report.deleted)} deleted, "
        f"{len(report.blocked)} blocked, {len(report.failed)} failed"
    )
    for line in report.blocked:
        print(f"  blocked: {line}")
    for line in report.failed:
        print(f"  failed: {line}")
    if report.blocked or report.failed:
        return 1
    return 0


async def rebuild_index(confirm_deletions: bool) -> int:
    """Create the index again and load all sources. Returns the exit code."""
    answer = input("Delete the index and load both sources again? Type yes: ")
    if answer != "yes":
        return 1
    await search_index.delete_index()
    exit_code = 0
    for source_type in SOURCES:
        if await load(source_type, confirm_deletions, rebuild=True) != 0:
            exit_code = 1
    return exit_code


async def main(args: argparse.Namespace) -> int:
    """Do what the command says. Returns the exit code."""
    try:
        if args.command == "approve":
            return await approve(args.source, args.path)
        if args.rebuild_index:
            return await rebuild_index(args.confirm_deletions)
        return await load(args.command, args.confirm_deletions, args.rebuild)
    finally:
        await close_all()


def read_arguments(arguments: list[str]) -> argparse.Namespace:
    """Read the command line, and stop with a message if something is missing."""
    parser = argparse.ArgumentParser(prog="python -m srebuddy.ingest")
    parser.add_argument("command", nargs="?", choices=[*SOURCES, "approve"], help="the source to load, or approve")
    parser.add_argument("source", nargs="?", choices=SOURCES, help="only for approve")
    parser.add_argument("path", nargs="?", help="only for approve")
    parser.add_argument("--confirm-deletions", action="store_true", help="allow more than 20%% deletions")
    parser.add_argument("--rebuild", action="store_true", help="load every document again")
    parser.add_argument("--rebuild-index", action="store_true", help="create the index again and load both sources")
    args = parser.parse_args(arguments)
    if args.command == "approve" and not args.path:
        parser.error("approve needs a source and a path")
    if args.command != "approve" and args.source:
        parser.error("load one source at a time")
    if not args.command and not args.rebuild_index:
        parser.error("name a source")
    return args


def check_branch() -> None:
    """Stop unless the Git branch is main, because all developers share one index."""
    if git("branch", "--show-current") != "main":
        raise SystemExit("Only the main branch may load the index. To test a change, run: python -m evals.ingestion")


if __name__ == "__main__":
    command_line = read_arguments(sys.argv[1:])
    check_branch()
    sys.exit(asyncio.run(main(command_line)))
