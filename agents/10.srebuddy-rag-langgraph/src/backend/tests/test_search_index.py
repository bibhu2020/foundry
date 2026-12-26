"""Tests for the search: its filter, its keywords and its limits."""

import asyncio
from dataclasses import asdict

from azure.core.exceptions import ResourceNotFoundError
from srebuddy import search_index
from srebuddy.models import Chunk

BOTH_SOURCES = "search.in(source_type, 'wiki,sharepoint', ',')"


def test_filter_without_applications():
    assert search_index.build_filter([], True, search_index.SOURCES) == BOTH_SOURCES
    assert search_index.build_filter([], False, search_index.SOURCES) == f"{BOTH_SOURCES} and is_active eq true"


def test_filter_for_an_application_includes_general_documents():
    expected = f"{BOTH_SOURCES} and search.in(application, 'Meridian,All', ',')"
    assert search_index.build_filter(["Meridian"], True, search_index.SOURCES) == expected


def test_filter_for_an_agenticai_app_includes_their_shared_documents():
    expected = f"{BOTH_SOURCES} and search.in(application, 'AgenticAI News,Meridian,All,AgenticAI', ',')"
    assert search_index.build_filter(["AgenticAI News", "Meridian"], True, search_index.SOURCES) == expected


def test_filter_for_the_ingestion_check():
    assert search_index.build_filter([], True, ("check",)) == "search.in(source_type, 'check', ',')"


def test_operators_are_removed_from_the_query():
    words = search_index.keywords('why -m "1" (a|b) c:\\x* ~y +z', [])
    assert words.split() == ["why", "m", "1", "a", "b", "c:", "x", "y", "z"]


def test_exact_terms_become_phrases():
    assert search_index.keywords("why", ['say "hi"\\', "HTTP 502", " "]) == 'why "say hi" "HTTP 502"'


# --- limits ---


def make_chunk(document_id: str, number: int, section: str) -> Chunk:
    return Chunk(
        id=f"{document_id}-{number}",
        document_id=document_id,
        chunk_number=number,
        source_type="wiki",
        doc_type="SOP",
        application="All",
        title="Title",
        section=section,
        content="text",
        url="/a.md",
        document_date="2026-01-02",
        is_active=True,
        is_generated=False,
    )


class FakeSearch:
    """Finds the ranked chunks in their order, and any chunk by its ID."""

    def __init__(self, ranked: list[Chunk], others: list[Chunk]):
        self.ranked = ranked
        self.by_id = {chunk.id: asdict(chunk) for chunk in ranked + others}

    async def search(self, **options):
        return self.results()

    async def results(self):
        for chunk in self.ranked:
            yield asdict(chunk)

    async def get_document(self, key, selected_fields):
        if key not in self.by_id:
            raise ResourceNotFoundError
        return self.by_id[key]


class FakeEmbeddings:
    async def aembed_query(self, query):
        return [0.0]


def find_ids(monkeypatch, ranked: list[Chunk], others: list[Chunk]) -> list[str]:
    monkeypatch.setattr(search_index, "search", FakeSearch(ranked, others))
    monkeypatch.setattr(search_index, "embeddings", FakeEmbeddings())
    chunks = asyncio.run(search_index.find_chunks("question", [], [], False))
    return [chunk.id for chunk in chunks]


def test_at_most_3_chunks_per_document_and_8_in_all(monkeypatch):
    ranked = [make_chunk("a", number, f"section {number}") for number in range(0, 50, 10)]
    ranked += [make_chunk(document_id, 0, "section") for document_id in "bcdefgh"]
    assert find_ids(monkeypatch, ranked, []) == ["a-0", "a-10", "a-20", "b-0", "c-0", "d-0", "e-0", "f-0"]


def test_the_next_chunk_is_added_if_the_section_continues(monkeypatch):
    ranked = [make_chunk("a", 1, "Steps"), make_chunk("b", 0, "Steps"), make_chunk("a", 0, "Steps")]
    ranked += [make_chunk("c", 0, "Steps")]
    others = [make_chunk("a", 2, "Steps"), make_chunk("b", 1, "Another section"), make_chunk("c", 1, "Steps")]
    # a-2 continues a-1. b-1 is another section. c-0 isn't among the first 3
    assert find_ids(monkeypatch, ranked, others) == ["a-0", "a-1", "a-2", "b-0", "c-0"]
