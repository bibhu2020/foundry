"""Tests for splitting documents into chunks."""

import asyncio

from srebuddy.config import CHUNK_MAX_TOKENS, DATA_DIR, SOURCES, count_tokens
from srebuddy.ingest import extract
from srebuddy.ingest.folder import fetch, list_changes
from srebuddy.ingest.split import split
from srebuddy.models import Change, Chunk, Document, Section

SENTENCE = "The gateway stops calling the backend after three failures. "


def make_chunks(sections: list[Section], status: str = "Current") -> list[Chunk]:
    document = Document("Title", "Meridian", "SOP", status, "2026-01-02", sections)
    change = Change("a.md", "a.md", "upsert", "/a.md", "2026-01-02", {})
    return split(document, change, "wiki")


def split_text(text: str) -> list[str]:
    """The contents of the chunks of a document with one section."""
    contents = [chunk.content for chunk in make_chunks([Section("Heading", text, False)])]
    for content in contents:
        assert content.startswith("Title (Meridian)\nHeading\n\n")
        assert count_tokens(content) <= CHUNK_MAX_TOKENS
    return contents


def test_short_neighbours_share_a_chunk():
    chunks = make_chunks([Section("One", "first", False), Section("Two", "second", False)])
    assert len(chunks) == 1
    assert chunks[0].content == "Title (Meridian)\nOne\n\nfirst\n\nTwo\n\nsecond"
    assert chunks[0].section == "One"
    assert chunks[0].id == chunks[0].document_id + "-0"


def test_generated_text_never_shares_a_chunk_with_normal_text():
    chunks = make_chunks(
        [Section("One", "first", False), Section("Image", "a diagram", True), Section("Two", "second", False)]
    )
    assert [chunk.is_generated for chunk in chunks] == [False, True, False]


def test_outdated_documents_are_not_active():
    section = Section("One", "first", False)
    assert make_chunks([section], status="Final")[0].is_active
    assert not make_chunks([section], status="Deprecated")[0].is_active
    assert not make_chunks([section], status="Superseded")[0].is_active


def test_a_long_section_is_cut_between_paragraphs():
    paragraphs = [f"Paragraph {number}. {SENTENCE * 8}".strip() for number in range(20)]
    contents = split_text("\n\n".join(paragraphs))
    assert len(contents) > 1
    for paragraph in paragraphs:
        assert sum(paragraph in content for content in contents) == 1


def check_stays_whole(block: str) -> None:
    """Check that a block of 500 to 750 tokens isn't cut, although it is over the target size."""
    assert 500 < count_tokens(block) < 750
    contents = split_text(f"{SENTENCE * 25}\n\n{block}\n\n{SENTENCE * 25}")
    assert any(block in content for content in contents)


def test_a_list_below_the_limit_stays_whole():
    items = [f"{number}. {SENTENCE * 3}\n   ```\n   run step {number}\n   ```" for number in range(1, 13)]
    check_stays_whole("\n\n".join(items))


def test_a_table_below_the_limit_stays_whole():
    rows = [f"| name {number} | {SENTENCE} |" for number in range(36)]
    check_stays_whole("| Name | Value |\n|---|---|\n" + "\n".join(rows))


def test_code_below_the_limit_stays_whole():
    lines = [f"kubectl get pod number-{number} -n production" for number in range(55)]
    check_stays_whole("```bash\n" + "\n".join(lines) + "\n```")


def test_a_long_table_repeats_its_header():
    header = "| Name | Value |\n|---|---|\n"
    rows = [f"| name {number} | {SENTENCE} |" for number in range(200)]
    contents = split_text(header + "\n".join(rows))
    assert len(contents) > 2
    for content in contents:
        assert header in content
    for row in rows:
        assert sum(row in content for content in contents) == 1


def test_long_code_repeats_its_fence_marks():
    lines = [f"kubectl get pod number-{number} -n production" for number in range(200)]
    contents = split_text("```bash\n" + "\n".join(lines) + "\n```")
    assert len(contents) > 1
    for content in contents:
        assert content.count("```bash\n") == 1
        assert content.endswith("\n```")
    for line in lines:
        assert sum(line in content for content in contents) == 1


def test_a_long_list_is_cut_between_items():
    items = [f"{number}. {SENTENCE * 3}\n   More about step {number}." for number in range(1, 60)]
    contents = split_text("\n".join(items))
    assert len(contents) > 1
    for item in items:
        assert sum(item in content for content in contents) == 1


def test_a_command_stays_with_the_sentence_before_it():
    command = "Then run this:\n\n```bash\nkubectl get pods\n```"
    # With different lengths of text before it, the first chunk ends at different places around the command
    chunks_with_command = set()
    for length in range(30, 60):
        contents = split_text(f"{SENTENCE * length}\n\n{command}\n\n{SENTENCE * 30}")
        numbers = [number for number, content in enumerate(contents) if command in content]
        assert len(numbers) == 1
        chunks_with_command.add(numbers[0])
    assert chunks_with_command == {0, 1}


def test_one_very_long_paragraph_is_cut():
    assert len(split_text(SENTENCE * 400)) > 1


def test_all_samples_stay_within_the_limit(monkeypatch):
    async def describe(image):
        return SENTENCE * 100  # a long description

    monkeypatch.setattr(extract, "describe", describe)
    for source in SOURCES:
        folder = DATA_DIR / source
        for change in list_changes(folder, source, {}):
            document = asyncio.run(extract.extract(fetch(folder, change), change))
            chunks = split(document, change, source)
            assert chunks
            for chunk in chunks:
                assert count_tokens(chunk.content) <= CHUNK_MAX_TOKENS
