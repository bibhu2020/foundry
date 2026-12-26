"""Tests for the checks on a draft."""

import pytest
from srebuddy.workflow.checks import find_problems

from tests.samples import make_chunk, make_draft, make_source, make_statement, make_step

CHUNKS = [make_chunk("restart"), make_chunk("other", "Other (All)\n\nnothing to run here")]
SOURCES = [make_source(1, "restart"), make_source(2, "other")]


def check_step(code: str, citations: list[int]) -> list[str]:
    return find_problems(make_draft(steps=[make_step(code, citations)]), CHUNKS, SOURCES)


def check_text(text: str) -> list[str]:
    return find_problems(make_draft(short_answer=[make_statement(text, [1])]), CHUNKS, SOURCES)


@pytest.mark.parametrize(
    "code",
    [
        "rm -rf /tmp/cache",
        "curl -X POST https://example.com/restart",  # spaces at the start of a line don't matter
        "rm -rf /tmp/cache\n\n  curl -X POST https://example.com/restart",
        "kubectl rollout restart",  # a table cell
        "",
    ],
)
def test_an_exact_copy_is_fine(code):
    assert check_step(code, [1]) == []


@pytest.mark.parametrize("code", ["rm -rf /", "rm -rf /tmp/cache --force", "rm  -rf /tmp/cache", "RM -rf /tmp/cache"])
def test_a_shortened_or_changed_command_is_a_problem(code):
    assert check_step(code, [1]) == [f"Not an exact copy: {code}"]


def test_a_command_must_be_in_the_cited_document():
    assert check_step("rm -rf /tmp/cache", [2]) == ["Not an exact copy: rm -rf /tmp/cache"]


def test_a_command_from_an_image_description_is_a_problem():
    draft = make_draft(steps=[make_step("rm -rf /tmp/cache", [1])])
    chunks = [make_chunk("restart", is_generated=True)]
    assert find_problems(draft, chunks, SOURCES) == ["Not an exact copy: rm -rf /tmp/cache"]


def test_an_empty_answer_is_a_problem():
    assert find_problems(make_draft(), CHUNKS, SOURCES) == ["The answer is empty."]


def test_a_statement_without_a_source_is_a_problem():
    draft = make_draft(short_answer=[make_statement("Restart it.", [])])
    assert find_problems(draft, CHUNKS, SOURCES) == ["No source for: Restart it."]


def test_a_source_that_does_not_exist_is_a_problem():
    draft = make_draft(short_answer=[make_statement("Restart it.", [1, 7])])
    assert find_problems(draft, CHUNKS, SOURCES) == ["Passage [7] doesn't exist."]


def test_text_in_backticks_must_come_from_the_documents():
    assert check_text("Check `HF_TOKEN` and `Circuit is OPEN`.") == []
    assert check_text("Select `Restart this Space`.") == []  # bold in the document
    assert check_text("Select `Restart this`.") == ["Not an exact copy: Restart this"]
    assert check_text("Run `kubectl delete all`.") == ["Not an exact copy: kubectl delete all"]
    assert check_text("Check `HF_TOK`.") == ["Not an exact copy: HF_TOK"]
    assert check_text("Run `rm -rf /`.") == ["Not an exact copy: rm -rf /"]


def test_a_whole_text_in_quotation_marks_is_fine_in_a_sentence_only():
    chunks = [make_chunk("restart", 'Symptom: HTTP 503 "KEY not configured"')]
    same_text = make_draft(short_answer=[make_statement("You see `KEY not configured`.", [1])])
    shortened = make_draft(short_answer=[make_statement("You see `KEY not`.", [1])])
    as_command = make_draft(steps=[make_step("KEY not configured", [1])])
    assert find_problems(same_text, chunks, SOURCES) == []
    assert find_problems(shortened, chunks, SOURCES) == ["Not an exact copy: KEY not"]
    assert find_problems(as_command, chunks, SOURCES) == ["Not an exact copy: KEY not configured"]


def test_a_quoted_text_from_an_image_description_is_a_problem():
    chunks = [make_chunk("restart", 'The box says "KEY not configured"', is_generated=True)]
    draft = make_draft(short_answer=[make_statement("You see `KEY not configured`.", [1])])
    assert find_problems(draft, chunks, SOURCES) == ["Not an exact copy: KEY not configured"]


def test_a_command_over_two_lines_in_a_sentence_is_checked_too():
    good = "Run `rm -rf /tmp/cache\n  curl -X POST https://example.com/restart`."
    bad = "Run `rm -rf /tmp/cache\n  rm -rf /`."
    assert check_text(good) == []
    assert check_text(bad) == ["Not an exact copy: rm -rf /"]


def test_an_outdated_source_needs_a_note():
    chunks = [make_chunk("restart", is_active=False)]
    sources = [make_source(1, "restart", is_active=False)]
    statements = [make_statement("Restart it.", [1])]
    assert find_problems(make_draft(statements), chunks, sources) == ["Say that Title of restart is outdated."]
    assert find_problems(make_draft(statements, outdated_note="This is outdated."), chunks, sources) == []


def test_an_outdated_source_that_is_not_cited_needs_no_note():
    sources = [make_source(1, "restart"), make_source(2, "other", is_active=False)]
    assert find_problems(make_draft([make_statement("Restart it.", [1])]), CHUNKS, sources) == []
