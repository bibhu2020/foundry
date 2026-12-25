"""The folder source: lists and fetches the sample documents."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from srebuddy.ingest.extract import FILE_ENDINGS
from srebuddy.models import Change


def list_changes(folder: Path, source_type: str, known: dict[str, dict]) -> list[Change]:
    """What is new, changed or deleted, compared with the known documents."""
    paths = list_paths(folder)
    changes = []
    for path in paths:
        file_hash = hashlib.sha256((folder / path).read_bytes()).hexdigest()
        if path not in known or known[path]["hash"] != file_hash:
            changes.append(make_upsert(folder, source_type, path))

    # Deletions come last, so that a renamed document never disappears from the index
    for path, item in known.items():
        if path not in paths:
            changes.append(Change(item["native_id"], path, "delete", item["url"], item["modified"], {}))
    return changes


def list_paths(folder: Path) -> list[str]:
    """The path of each supported file, starting from the folder, in alphabetical order."""
    paths = []
    for file in folder.rglob("*"):
        if file.is_file() and file.suffix.lower() in FILE_ENDINGS:
            paths.append(file.relative_to(folder).as_posix())
    return sorted(paths)


def make_upsert(folder: Path, source_type: str, path: str) -> Change:
    """The change for a new or changed file."""
    modified = datetime.fromtimestamp((folder / path).stat().st_mtime, UTC).date().isoformat()
    return Change(path, path, "upsert", f"/api/documents/{source_type}/{path}", modified, {})


def fetch(folder: Path, change: Change) -> bytes:
    """The content of one document."""
    return (folder / change.path).read_bytes()
