"""Retrieval check: does the first search find every document that a question needs?

A question passes if all its sources are among the first 5 documents. Run it with: python -m evals.retrieval
It reads the shared index, and saves nothing.
"""

import asyncio
import json
import sys
from pathlib import PurePosixPath

from srebuddy.clients import close_all
from srebuddy.config import DATA_DIR
from srebuddy.ingest.extract import FILE_ENDINGS
from srebuddy.models import Turn
from srebuddy.workflow import graph
from srebuddy.workflow.compress import divide, summarize

TARGET = 0.95
FIRST_DOCUMENTS = 5
AT_THE_SAME_TIME = 5  # questions


def read_questions() -> list[dict]:
    """All questions that the documents can answer."""
    lines = (DATA_DIR / "_eval" / "questions.jsonl").read_text().splitlines()
    questions = [json.loads(line) for line in lines]
    return [question for question in questions if question["kind"] == "answerable"]


def can_be_found(question: dict) -> bool:
    """Whether all sources have a file type that ingestion supports already."""
    endings = [PurePosixPath(path).suffix for path in question["sources"]]
    return all(ending in FILE_ENDINGS for ending in endings)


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
    """Search for one question and print the result."""
    async with limit:
        paths, query = await find_documents(question)
    missing = [path for path in question["sources"] if path not in paths[:FIRST_DOCUMENTS]]
    if not missing:
        print(f"PASSED  {question['id']}")
        return True
    print(f"FAILED  {question['id']} {question['question']}\n  query: {query}\n  missing: {missing}\n  found: {paths}")
    return False


async def main() -> int:
    """Check all questions. Returns the exit code."""
    graph.show_progress = lambda text: None  # the nodes run outside the workflow here, so nobody is listening
    questions = read_questions()
    supported = [question for question in questions if can_be_found(question)]
    limit = asyncio.Semaphore(AT_THE_SAME_TIME)
    try:
        results = await asyncio.gather(*(check_question(question, limit) for question in supported))
    finally:
        await close_all()

    share = sum(results) / len(results)
    print(f"{sum(results)} of {len(results)} passed ({share:.0%}). Target: {TARGET:.0%}")
    print(f"{len(questions) - len(supported)} skipped, because their file types aren't supported yet")
    return 0 if share >= TARGET else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
