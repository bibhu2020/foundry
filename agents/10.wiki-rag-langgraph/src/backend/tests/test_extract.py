"""Tests for reading documents. Only Markdown for now."""

import asyncio

import frontmatter
import pytest
from srebuddy.config import DATA_DIR, SOURCES
from srebuddy.ingest.extract import extract
from srebuddy.ingest.folder import list_changes
from srebuddy.models import Change, Document


def read(text: str, path: str = "general/some-page.md") -> Document:
    change = Change(path, path, "upsert", "", "2026-01-02", {})
    return asyncio.run(extract(text.encode(), change))


@pytest.mark.parametrize("source", SOURCES)
def test_metadata_of_all_samples(source):
    changes = list_changes(DATA_DIR / source, source, {})
    assert changes
    for change in changes:
        text = (DATA_DIR / source / change.path).read_text()
        expected = frontmatter.loads(text)
        document = read(text, change.path)
        assert document.title == expected["title"]
        assert document.application == expected["application"]
        assert document.doc_type == expected["doc_type"]
        assert document.status == expected["status"]
        assert document.document_date == str(expected["last_reviewed"])
        assert document.sections


def test_sections_have_the_path_of_their_headings():
    document = read("# Page\n\nIntro\n\n## Restart\n\nDo it\n\n### Verify\n\nLook\n\n## Other\n\nMore")
    sections = [(section.heading, section.text) for section in document.sections]
    assert document.title == "Page"
    assert sections == [("", "Intro"), ("Restart", "Do it"), ("Restart > Verify", "Look"), ("Other", "More")]


def test_a_comment_in_a_code_block_is_not_a_heading():
    document = read("## Run\n\n```bash\n# first\nls\n```\n\n## Next\n\ntext")
    assert [section.heading for section in document.sections] == ["Run", "Next"]
    assert document.sections[0].text == "```bash\n# first\nls\n```"


def test_missing_metadata_comes_from_the_path_and_the_text():
    document = read("Last reviewed: 2026-03-04\n\ntext", "agenticai/news-superseded.md")
    assert document.title == "news-superseded"
    assert document.application == "AgenticAI"
    assert document.doc_type == "agenticai"
    assert document.status == "Superseded"
    assert document.document_date == "2026-03-04"


def test_the_most_exact_application_name_wins():
    assert read("text", "general/agenticai-news-outage.md").application == "AgenticAI News"


def test_defaults_when_nothing_is_known():
    document = read("text", "page.md")
    assert document.application == "All"
    assert document.doc_type == "Reference"
    assert document.status == "Current"
    assert document.document_date == "2026-01-02"


def test_other_file_types_are_refused():
    with pytest.raises(ValueError, match="Unsupported"):
        read("text", "program.exe")
