"""Data shapes that several files share."""

import hashlib
from dataclasses import dataclass
from typing import TypedDict


@dataclass
class Change:
    """One document that a source reports as new, changed or deleted."""

    native_id: str  # stable ID in the source; for folders, the same as path
    path: str  # "general/restart-a-space-sop.md"
    kind: str  # "upsert" or "delete"
    url: str  # "/api/documents/wiki/general/restart-a-space-sop.md"
    modified: str  # ISO date
    metadata: dict  # what the source knows; empty for folders


@dataclass
class Section:
    """A part of a document under one heading."""

    heading: str  # "Restart > Verify"
    text: str  # Markdown
    is_generated: bool  # True for an image description


@dataclass
class Document:
    """The text and metadata of one document."""

    title: str
    application: str
    doc_type: str
    status: str
    document_date: str
    sections: list[Section]


@dataclass
class Chunk:
    """One index entry. The names are the same as those of the index fields."""

    id: str
    document_id: str
    chunk_number: int
    source_type: str
    doc_type: str
    application: str
    title: str
    section: str
    content: str
    url: str
    document_date: str
    is_active: bool
    is_generated: bool
    content_vector: list[float] | None = None


@dataclass
class Source:
    """What a citation number points to."""

    number: int
    title: str
    url: str
    source_type: str
    document_date: str
    is_active: bool


class Turn(TypedDict):
    """One saved question and answer."""

    id: str  # the answer ID
    type: str  # always "turn"
    number: int
    question: str  # after secrets were removed
    query: str
    answer: str
    outcome: str
    sources: list[dict]
    found: list[str]  # document IDs
    code_version: str
    seconds: float
    created_at: str


def make_document_id(source_type: str, native_id: str) -> str:
    """The ID of a document in the index and in the ingestion state."""
    return hashlib.sha256(f"{source_type}:{native_id}".encode()).hexdigest()
