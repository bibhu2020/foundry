"""Retrieval check: does the first search find every document that a question needs?

A question passes if all its sources are among the first 5 documents. Run it with: python -m evals.retrieval
It reads the shared index, and saves nothing.
"""

import asyncio
import json
import sys

from srebuddy.clients import close_all
from srebuddy.config import DATA_DIR
from srebuddy.models import Turn
from srebuddy.workflow import graph
from srebuddy.workflow.compress import divide, summarize

TARGET = 0.95
FIRST_DOCUMENTS = 5
AT_THE_SAME_TIME = 5  # questions


def read_questions() -> list[dict]:
    """All test questions."""
    lines = (DATA_DIR / "_eval" / "questions.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


def make_turn(question: str, answer: str, outcome: str) -> Turn:
    """An earlier turn, with only the fields that the workflow reads."""
    return {"question": question, "answer": answer, "outcome": outcome}


async def make_state(question: dict) -> dict:
    """The state of the workflow just before `understand`."""
    turns = [make_turn(turn["question"], turn["answer"], "answered") for turn in question.get("history", [])]
    summary = ""
    if question.get("compress_history"):
        old_turns, turns = divide(turns)
        summary = await summarize("", old_turns)
        if not summary:
            raise RuntimeError(f"{question['id']}: the history could not be compressed")
    return {
        "question": question["question"],
        "conversation": {"summary": summary},
        "recent_turns": turns,
        "searches": 0,
    }


async def find_documents(question: dict) -> tuple[list[str], str]:
    """The paths of the documents that the first search finds, in order, and the query that was used."""
    state = await make_state(question)
    state.update(await graph.understand(state))
    if question.get("reply"):
        # A vague question: SREBuddy should have asked for details, and now it gets them
        clarifying_question = state.get("clarifying_question", "")
        state["recent_turns"] = [make_turn(question["question"], clarifying_question, "needs_details")]
        state["question"] = question["reply"]
        state.update(await graph.understand(state))
    if "query" not in state:
        return [], f"no search, but {state['outcome']}"
    state.update(await graph.retrieve(state))
    paths = [source.url.removeprefix("/api/documents/") for source in state["sources"]]
    return paths, state["query"]


async def check_question(question: dict, limit: asyncio.Semaphore) -> bool:
    """Search for one question. Prints the details if a source is missing."""
    async with limit:
        paths, query = await find_documents(question)
    missing = [path for path in question["sources"] if path not in paths[:FIRST_DOCUMENTS]]
    if not missing:
        return True
    print(f"FAILED  {question['id']} {question['question']}\n  query: {query}\n  missing: {missing}\n  found: {paths}")
    return False


async def check_questions(questions: list[dict]) -> list[bool]:
    """Whether the search found all sources, for each question that the documents can answer."""
    graph.show_progress = lambda text: None  # the nodes run outside the workflow here, so nobody is listening
    limit = asyncio.Semaphore(AT_THE_SAME_TIME)
    answerable = [question for question in questions if question["kind"] == "answerable"]
    return await asyncio.gather(*(check_question(question, limit) for question in answerable))


async def main() -> int:
    """Check all questions. Returns the exit code."""
    try:
        results = await check_questions(read_questions())
    finally:
        await close_all()
    share = sum(results) / len(results)
    print(f"{sum(results)} of {len(results)} passed ({share:.0%}). Target: {TARGET:.0%}")
    return 0 if share >= TARGET else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
