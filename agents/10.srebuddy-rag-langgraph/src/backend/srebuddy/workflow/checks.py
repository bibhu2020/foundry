"""Checks on a draft, before anyone sees it.

They prove that commands were copied exactly and that sources exist. They can't tell whether the advice fits.
"""

import re

from srebuddy.models import Chunk, Source
from srebuddy.workflow.prompts import AnswerDraft, Statement, Step

CODE_SPAN = r"`([^`]+)`"  # `text in backticks`, which may go over several lines
BOLD_SPAN = r"\*\*([^*\n]+)\*\*"  # **the name of a button**
QUOTED_SPAN = r'["“]([^"“”\n]+)["”]'  # "an error message"


def find_problems(draft: AnswerDraft, chunks: list[Chunk], sources: list[Source]) -> list[str]:
    """What is wrong with the draft, in words that help the model to correct it."""
    statements = [*draft.short_answer, *draft.likely_cause, *draft.steps, *draft.watch_out]
    if not statements:
        return ["The answer is empty."]

    problems = []
    for statement in statements:
        problems += check_citations(statement, sources)
        cited_chunks = find_cited_chunks(statement.citations, chunks, sources)
        problems += check_code_spans(statement.text, cited_chunks, chunks)
    for step in draft.steps:
        cited_chunks = find_cited_chunks(step.citations, chunks, sources)
        problems += check_lines(step.code, cited_chunks)
    problems += check_code_spans(draft.outdated_note, chunks, chunks)
    problems += check_outdated_note(draft, statements, sources)
    return problems


def find_cited_chunks(citations: list[int], chunks: list[Chunk], sources: list[Source]) -> list[Chunk]:
    """The chunks of the cited documents."""
    cited_urls = [source.url for source in sources if source.number in citations]
    return [chunk for chunk in chunks if chunk.url in cited_urls]


def check_citations(statement: Statement | Step, sources: list[Source]) -> list[str]:
    """Every statement needs a source, and every source must exist."""
    if not statement.citations:
        first_words = " ".join(statement.text.split()[:8])
        return [f"No source for: {first_words}"]
    numbers = [source.number for source in sources]
    return [f"Passage [{number}] doesn't exist." for number in statement.citations if number not in numbers]


def check_lines(code: str, cited_chunks: list[Chunk]) -> list[str]:
    """Every line of code must be a whole line of a cited document.

    Parts of lines don't count: "rm -rf /tmp/x" contains "rm -rf /", so a shortened command would pass.
    """
    allowed_lines = find_lines(cited_chunks)
    problems = []
    for line in code.splitlines():
        line = line.strip()
        if line and line not in allowed_lines:
            problems.append(f"Not an exact copy: {line}")
    return problems


def check_code_spans(text: str, cited_chunks: list[Chunk], chunks: list[Chunk]) -> list[str]:
    """Text in backticks must come from the documents too."""
    problems = []
    for span in re.findall(CODE_SPAN, text):
        if re.search(r"\s", span.strip()):  # it has a space or a line break
            if span.strip() not in find_quoted_texts(cited_chunks):  # an error message is fine
                problems += check_lines(span, cited_chunks)  # it may be a command
        elif not is_whole_word_in(span.strip(), chunks):
            problems.append(f"Not an exact copy: {span}")
    return problems


def find_quoted_texts(chunks: list[Chunk]) -> set[str]:
    """Every whole text in quotation marks, except in image descriptions."""
    texts = set()
    for chunk in chunks:
        if not chunk.is_generated:
            texts.update(text.strip() for text in re.findall(QUOTED_SPAN, chunk.content))
    return texts


def is_whole_word_in(word: str, chunks: list[Chunk]) -> bool:
    """Whether a passage contains the word, and not only as a part of a longer one."""
    pattern = rf"(?<!\w){re.escape(word)}(?!\w)"
    return any(re.search(pattern, chunk.content) for chunk in chunks)


def find_lines(chunks: list[Chunk]) -> set[str]:
    """What a line of code may be: a whole line, a table cell, or a whole text in backticks or bold."""
    lines = set()
    for chunk in chunks:
        if chunk.is_generated:
            continue  # a model wrote it, so a command in it may be wrong
        for line in chunk.content.splitlines():
            lines.add(line.strip())
            lines.update(span.strip() for span in re.findall(CODE_SPAN, line))
            lines.update(span.strip() for span in re.findall(BOLD_SPAN, line))
            if line.strip().startswith("|"):
                lines.update(cell.strip() for cell in line.split("|"))
    return lines


def check_outdated_note(draft: AnswerDraft, statements: list[Statement | Step], sources: list[Source]) -> list[str]:
    """An answer that uses an outdated document must say so."""
    if draft.outdated_note:
        return []
    cited_numbers = []
    for statement in statements:
        cited_numbers += statement.citations
    problems = []
    for source in sources:
        if source.number in cited_numbers and not source.is_active:
            problems.append(f"Say that {source.title} is outdated.")
    return problems
