"""The workflow from a question to an answer: its state, its nodes and the edges between them.

build_graph() at the end shows the order of the nodes. Each node returns only the fields that it changes.
"""

import re
import time
import uuid
from dataclasses import asdict

from azure.core.exceptions import AzureError, ServiceRequestError, ServiceResponseError
from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import RetryPolicy

from srebuddy import search_index, secrets_scan, store
from srebuddy.clients import answer_chat, chat
from srebuddy.config import CODE_VERSION, COMPRESS_AFTER_TOKENS, COMPRESS_AFTER_TURNS, MAX_DRAFTS, MAX_SEARCHES
from srebuddy.models import Chunk, Source, Turn
from srebuddy.workflow import checks
from srebuddy.workflow.compress import compress_conversation, keep_newest, needs_compression, write_history
from srebuddy.workflow.prompts import (
    ANSWER_PROMPT,
    BROADEN_PROMPT,
    UNDERSTAND_PROMPT,
    AnswerDraft,
    NewQuery,
    Understanding,
)
from srebuddy.workflow.render import render

# Search once more if the connection breaks
SEARCH_RETRY = RetryPolicy(max_attempts=2, retry_on=(ServiceRequestError, ServiceResponseError))


class State(MessagesState):
    """What the nodes know. `messages` holds only the new message, and at the end the answer."""

    user_id: str  # from the server, never from the browser
    conversation_id: str
    started: float
    # The conversation so far
    conversation: dict | None  # as read, with its summary
    recent_turns: list[Turn]
    history_available: bool
    # The question
    question: str  # the new message without secrets
    secrets_removed: int
    query: str  # the full question, which makes sense without the conversation
    applications: list[str]  # empty means all
    exact_terms: list[str]
    include_inactive: bool
    clarifying_question: str
    # The search and the answer
    chunks: list[Chunk]
    sources: list[Source]
    draft: AnswerDraft | None
    problems: list[str]  # why the last draft failed its checks
    searches: int
    drafts: int
    # The result
    outcome: str  # answered, needs_details, not_found, out_of_scope or unverified
    answer: str
    answer_id: str
    saved: bool


def show_progress(text: str) -> None:
    """Tell the user what is happening."""
    get_stream_writer()({"text": text})


# --- nodes ---


async def remove_secrets(state: State) -> dict:
    """Clean the question before anything is sent to a model or saved, and set the start values."""
    question, count = secrets_scan.remove_secrets(state["messages"][-1].text)
    return {
        "question": question,
        "secrets_removed": count,
        "started": time.monotonic(),
        "query": "",
        "clarifying_question": "",
        "chunks": [],
        "sources": [],
        "draft": None,
        "problems": [],
        "searches": 0,
        "drafts": 0,
        "outcome": "",
    }


async def load_history(state: State) -> dict:
    """Read the conversation so far."""
    try:
        conversation, turns = await store.load_conversation(state["user_id"], state["conversation_id"])
    except AzureError:  # answer anyway
        return {"conversation": None, "recent_turns": [], "history_available": False}
    return {"conversation": conversation, "recent_turns": turns, "history_available": True}


async def understand(state: State) -> dict:
    """Decide whether to search, to ask for details, or that the question is out of scope."""
    show_progress("Understanding the question")
    question = state["question"]
    turns = state["recent_turns"]
    summary = state["conversation"]["summary"] if state["conversation"] else ""
    newest_turns = keep_newest(turns, COMPRESS_AFTER_TURNS, COMPRESS_AFTER_TOKENS)
    prompt = f"{write_history(summary, newest_turns)}\n\nNew message from the engineer:\n{question}"
    model = chat.with_structured_output(Understanding)
    result = await model.ainvoke([("system", UNDERSTAND_PROMPT), ("human", prompt)])

    # After one clarifying question, always search: never ask twice in a row
    just_asked = bool(turns) and turns[-1]["outcome"] == "needs_details"
    if result.decision == "ask" and result.clarifying_question and not just_asked:
        return {"outcome": "needs_details", "clarifying_question": result.clarifying_question}
    if result.decision == "out_of_scope" and not just_asked:
        return {"outcome": "out_of_scope"}

    query = result.query
    if not query and just_asked:
        query = f"{turns[-1]['question']} {question}"
    if not query:
        query = question
    return {
        "query": query,
        "applications": keep_named(result.applications, prompt),
        "exact_terms": result.exact_terms,
        "include_inactive": result.include_inactive,
    }


def keep_named(applications: list[str], text: str) -> list[str]:
    """Only the applications that the text names. The model sometimes guesses one, which would hide the right document."""
    named = []
    for application in applications:
        short_name = application.split()[-1]  # "News" for "AgenticAI News"
        if short_name.lower() in text.lower():
            named.append(application)
    return named


async def retrieve(state: State) -> dict:
    """Search the documents."""
    if state["searches"] == 0:
        show_progress("Searching the documents")
    else:
        show_progress("Searching again")
    chunks = await search_index.find_chunks(
        state["query"], state["applications"], state["exact_terms"], state["include_inactive"]
    )
    return {
        "chunks": chunks,
        "sources": make_sources(chunks),
        "searches": state["searches"] + 1,
        "drafts": 0,
        "problems": [],
    }


async def broaden(state: State) -> dict:
    """Ask the same question in other words, for all applications."""
    model = chat.with_structured_output(NewQuery)
    result = await model.ainvoke([("system", BROADEN_PROMPT), ("human", state["query"])])
    return {"query": result.query, "applications": [], "draft": None}


async def answer(state: State) -> dict:
    """Write a draft from the passages."""
    show_progress("Writing the answer")
    prompt = f"Question: {state['query']}\n\nPassages:\n\n{write_passages(state['chunks'], state['sources'])}"
    if state["problems"]:
        problems = "\n".join(f"- {problem}" for problem in state["problems"])
        prompt += f"\n\nYour last draft had these problems. Write the answer again without them:\n{problems}"
    model = answer_chat.with_structured_output(AnswerDraft)
    draft = await model.ainvoke([("system", ANSWER_PROMPT), ("human", prompt)])
    for step in draft.steps:
        step.code = remove_backticks(step.code)
    return {"draft": draft, "drafts": state["drafts"] + 1}


async def check(state: State) -> dict:
    """Compare the draft with the passages."""
    show_progress("Checking the answer")
    return {"problems": checks.find_problems(state["draft"], state["chunks"], state["sources"])}


async def publish(state: State) -> dict:
    """Write the only message that the user sees."""
    outcome = state["outcome"]
    if not outcome:
        outcome = decide_outcome(state["draft"], state["problems"])
    text, sources = render({**state, "outcome": outcome})
    return {
        "outcome": outcome,
        "answer": text,
        "answer_id": str(uuid.uuid4()),
        "sources": sources,
        "messages": [AIMessage(text)],
    }


async def save_turn(state: State) -> dict:
    """Save the question and the answer. The answer is shown after this, even if saving fails."""
    turn = {
        "id": state["answer_id"],
        "type": "turn",
        "question": state["question"],
        "query": state["query"],
        "answer": state["answer"],
        "outcome": state["outcome"],
        "sources": [asdict(source) for source in state["sources"]],
        "found": list(dict.fromkeys(chunk.document_id for chunk in state["chunks"])),  # without duplicates
        "code_version": CODE_VERSION,
        "seconds": round(time.monotonic() - state["started"], 1),
        "created_at": store.now().isoformat(),
    }
    try:
        await store.save_turn(state["user_id"], state["conversation_id"], turn)
    except AzureError:
        return {"saved": False}
    return {"saved": True}


async def compress(state: State) -> dict:
    """Shorten a long conversation."""
    await compress_conversation(state["user_id"], state["conversation_id"])
    return {}


# --- helpers for the nodes ---


def make_sources(chunks: list[Chunk]) -> list[Source]:
    """One source for each document, numbered from 1 in the order of the chunks."""
    sources = {}
    for chunk in chunks:
        if chunk.document_id not in sources:
            sources[chunk.document_id] = Source(
                number=len(sources) + 1,
                title=chunk.title,
                url=chunk.url,
                source_type=chunk.source_type,
                document_date=chunk.document_date,
                is_active=chunk.is_active,
            )
    return list(sources.values())


def write_passages(chunks: list[Chunk], sources: list[Source]) -> str:
    """The chunks as text for the prompt. Chunks of one document have the same number."""
    numbers = {source.url: source.number for source in sources}
    passages = []
    for chunk in chunks:
        header = f"[{numbers[chunk.url]}] {chunk.title} | {chunk.source_type} | {chunk.doc_type}"
        header += f" | reviewed {chunk.document_date}"
        header += " | CURRENT" if chunk.is_active else " | OUTDATED"
        if chunk.is_generated:
            header += " | IMAGE DESCRIPTION"
        passages.append(f"{header}\n{chunk.content}")
    return "\n\n".join(passages)


def remove_backticks(code: str) -> str:
    """The code without a pair of backticks around all of it, which is only formatting: "`ls`" becomes "ls"."""
    match = re.fullmatch(r"`([^`]+)`", code.strip())
    return match[1] if match else code


def decide_outcome(draft: AnswerDraft | None, problems: list[str]) -> str:
    """How a search ended."""
    if draft is None or not draft.answerable:
        return "not_found"
    if problems:
        return "unverified"
    return "answered"


# --- edges: each function returns the name of the next node ---


def after_understand(state: State) -> str:
    """Search, unless there is nothing to search for."""
    return "publish" if state["outcome"] else "retrieve"


def after_retrieve(state: State) -> str:
    """Answer if something was found."""
    if state["chunks"]:
        return "answer"
    return search_again_or_publish(state)


def after_answer(state: State) -> str:
    """Check the draft if the passages answer the question."""
    if state["draft"].answerable:
        return "check"
    return search_again_or_publish(state)


def search_again_or_publish(state: State) -> str:
    """Search again if there is a search left."""
    return "broaden" if state["searches"] < MAX_SEARCHES else "publish"


def after_check(state: State) -> str:
    """Write again if there are problems and a draft is left."""
    if state["problems"] and state["drafts"] < MAX_DRAFTS:
        return "answer"
    return "publish"


def after_save_turn(state: State) -> str:
    """Shorten the conversation if it has become too long."""
    return "compress" if needs_compression(state) else END


def build_graph() -> CompiledStateGraph:
    """The complete workflow. It has no checkpointer, because it never pauses halfway."""
    graph = StateGraph(State)
    graph.add_node("remove_secrets", remove_secrets)
    graph.add_node("load_history", load_history)
    graph.add_node("understand", understand)
    graph.add_node("retrieve", retrieve, retry_policy=SEARCH_RETRY)
    graph.add_node("broaden", broaden)
    graph.add_node("answer", answer)
    graph.add_node("check", check)
    graph.add_node("publish", publish)
    graph.add_node("save_turn", save_turn)
    graph.add_node("compress", compress)

    graph.add_edge(START, "remove_secrets")
    graph.add_edge("remove_secrets", "load_history")
    graph.add_edge("load_history", "understand")
    graph.add_conditional_edges("understand", after_understand, ["retrieve", "publish"])
    graph.add_conditional_edges("retrieve", after_retrieve, ["answer", "broaden", "publish"])
    graph.add_edge("broaden", "retrieve")
    graph.add_conditional_edges("answer", after_answer, ["check", "broaden", "publish"])
    graph.add_conditional_edges("check", after_check, ["answer", "publish"])
    graph.add_edge("publish", "save_turn")
    graph.add_conditional_edges("save_turn", after_save_turn, ["compress", END])
    graph.add_edge("compress", END)
    return graph.compile()
