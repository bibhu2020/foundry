"""Turns the result of the workflow into the Markdown that the user sees."""

import re
from dataclasses import replace

from srebuddy.models import Source
from srebuddy.workflow.prompts import AnswerDraft, Statement, Step

NOT_FOUND = "I couldn't find this in the documents."
CLOSEST_DOCUMENTS = "The closest documents are listed below."
OUT_OF_SCOPE = "I can only help with SRE questions about our applications."
UNVERIFIED = "I found documents about this, but I couldn't check my answer against them. Please read them directly."
SECRETS_REMOVED = "I removed a password or key from your question. If it was real, treat it as leaked."
NO_HISTORY = "I can't see earlier messages at the moment."


def render(state: dict) -> tuple[str, list[Source]]:
    """The text for the user, and the sources to list below it."""
    outcome = state["outcome"]
    sources = []
    if outcome == "answered":
        sources = find_cited_sources(state["draft"], state["sources"])
        text = render_answer(state["draft"], sources)
        sources = number_from_1(sources)
    elif outcome == "needs_details":
        text = state["clarifying_question"]
    elif outcome == "out_of_scope":
        text = OUT_OF_SCOPE
    elif outcome == "unverified":
        text = UNVERIFIED
        sources = state["sources"][:3]
    else:
        text = NOT_FOUND
        sources = state["sources"][:3]
        if sources:
            text += " " + CLOSEST_DOCUMENTS

    if state["secrets_removed"]:
        text += "\n\n" + SECRETS_REMOVED
    if not state["history_available"]:
        text += "\n\n" + NO_HISTORY
    return text, sources


def find_cited_sources(draft: AnswerDraft, sources: list[Source]) -> list[Source]:
    """The sources that the answer uses, still with their old numbers."""
    cited_numbers = []
    for statement in [*draft.short_answer, *draft.likely_cause, *draft.steps, *draft.watch_out]:
        cited_numbers += statement.citations
    return [source for source in sources if source.number in cited_numbers]


def number_from_1(sources: list[Source]) -> list[Source]:
    """The same sources with the numbers 1, 2, 3 and so on."""
    return [replace(source, number=number) for number, source in enumerate(sources, start=1)]


def render_answer(draft: AnswerDraft, cited_sources: list[Source]) -> str:
    """The answer in sections. Those without content are left out."""
    new_numbers = {source.number: number for number, source in enumerate(cited_sources, start=1)}
    sections = []
    if draft.outdated_note:
        sections.append(f"**Outdated** – {remove_passage_numbers(draft.outdated_note)}")
    if draft.short_answer:
        sections.append(render_statements(draft.short_answer, new_numbers))
    if draft.likely_cause:
        sections.append("**Likely cause** – " + render_statements(draft.likely_cause, new_numbers))
    if draft.steps:
        sections.append("**What to do**\n\n" + render_steps(draft.steps, new_numbers))
    if draft.watch_out:
        sections.append("**Watch out** – " + render_statements(draft.watch_out, new_numbers))
    return "\n\n".join(sections)


def render_statements(statements: list[Statement], new_numbers: dict[int, int]) -> str:
    """The statements as one paragraph."""
    texts = []
    for statement in statements:
        text = remove_passage_numbers(statement.text)
        texts.append(f"{text} {render_citations(statement.citations, new_numbers)}")
    return " ".join(texts)


def render_steps(steps: list[Step], new_numbers: dict[int, int]) -> str:
    """The steps as a numbered list, each with its command below it."""
    items = []
    for number, step in enumerate(steps, start=1):
        marker = f"{number}. "
        item = f"{marker}{remove_passage_numbers(step.text)} {render_citations(step.citations, new_numbers)}"
        if step.code:
            block = f"```{step.language}\n{step.code}\n```"
            indent = " " * len(marker)  # keeps the code block inside the list item
            for line in block.splitlines():
                item += f"\n{indent}{line}"
        items.append(item)
    return "\n".join(items)


def remove_passage_numbers(text: str) -> str:
    """The text without numbers such as [1] or [2, 3], which the model sometimes writes into it.

    They are the old numbers, so they could point to the wrong document. Text in backticks stays as it is.
    """
    cleaned = ""
    for part in re.split(r"(`[^`]+`)", text):  # the parts in backticks, and those between them
        if part.startswith("`"):
            cleaned += part
        else:
            cleaned += re.sub(r"\s*\[\d+(?:, ?\d+)*\]", "", part)
    return cleaned.strip()


def render_citations(citations: list[int], new_numbers: dict[int, int]) -> str:
    """The citations as [1][2]."""
    numbers = sorted({new_numbers[citation] for citation in citations})
    return "".join(f"[{number}]" for number in numbers)
