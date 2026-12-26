"""The backend for the web app. It listens on this computer only.

uvicorn srebuddy.api:app --host 127.0.0.1 --port 8000
"""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from azure.core.exceptions import AzureError, ClientAuthenticationError
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from openai import RateLimitError
from pydantic import BaseModel, Field, StringConstraints

from srebuddy import store
from srebuddy.clients import close_all
from srebuddy.config import DATA_DIR, MAX_QUESTION_CHARS, SOURCES
from srebuddy.workflow.graph import build_graph

ALLOWED_HOSTS = ("127.0.0.1:8000", "localhost:8000")

SEARCH_DOWN = "I can't reach the document index. Open the wiki or SharePoint directly."
MODEL_BUSY = "The AI model is busy. Try again in a minute."
NOT_SIGNED_IN = "Run `az login`, then ask again."
UNKNOWN_ERROR = "Something went wrong. Check the backend log."
STORAGE_DOWN = "I can't reach the saved conversations at the moment."
NOT_RATEABLE = "This answer can no longer be rated."

logging.basicConfig(format="%(levelname)s: %(message)s")
log = logging.getLogger("srebuddy")
log.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Close the Azure clients when the server stops."""
    yield
    await close_all()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
graph = build_graph()


@app.middleware("http")
async def only_local(request: Request, call_next) -> Response:
    """Refuse other websites. Only our web server calls this API, and it never sends an Origin."""
    if request.headers.get("host") not in ALLOWED_HOSTS or "origin" in request.headers:
        return Response(status_code=403)
    return await call_next(request)


# --- questions ---


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS)]
    conversation_id: uuid.UUID | None = None  # None starts a new conversation


@app.post("/api/chat", response_class=EventSourceResponse)
async def chat_endpoint(body: Question) -> AsyncIterator[ServerSentEvent]:
    """Answer a question. Sends progress events, and then one answer or error event."""
    conversation_id = str(body.conversation_id or uuid.uuid4())
    started = time.monotonic()
    state = {}
    answered = False
    try:
        workflow_input = {
            "messages": [("human", body.question)],
            "user_id": store.local_user_id(),
            "conversation_id": conversation_id,
        }
        async for mode, event in graph.astream(workflow_input, stream_mode=["custom", "updates"]):
            if mode == "custom":
                yield ServerSentEvent(event="progress", data=event)
                continue
            for node, changes in event.items():
                state.update(changes or {})
                if node == "save_turn":  # before compression, so that the user doesn't wait for it
                    answered = True
                    log_answer(state, time.monotonic() - started)
                    yield ServerSentEvent(event="answer", data=make_answer(state, conversation_id))
    except Exception as error:
        log.exception("The question failed")  # with the trace, but without the question
        if not answered:  # otherwise only the compression failed, and it is tried again after the next answer
            yield ServerSentEvent(event="error", data={"text": explain_error(error)})


def make_answer(state: dict, conversation_id: str) -> dict:
    """What the page needs to show an answer."""
    return {
        "answer_id": state["answer_id"],
        "conversation_id": conversation_id,
        "text": state["answer"],
        "outcome": state["outcome"],
        "sources": state["sources"],
        "saved": state["saved"],
    }


def log_answer(state: dict, seconds: float) -> None:
    """One line for each answer, without the question and the user."""
    log.info(
        "answer=%s outcome=%s sources=%s searches=%d drafts=%d seconds=%.1f",
        state["answer_id"],
        state["outcome"],
        [source.url for source in state["sources"]],
        state["searches"],
        state["drafts"],
        seconds,
    )


def explain_error(error: Exception) -> str:
    """What the user can do about an error."""
    if isinstance(error, ClientAuthenticationError):
        return NOT_SIGNED_IN
    if isinstance(error, RateLimitError):
        return MODEL_BUSY
    if isinstance(error, AzureError):  # the workflow handles the errors of Cosmos DB, so this is the search
        return SEARCH_DOWN
    return UNKNOWN_ERROR


# --- conversations and ratings ---


@app.exception_handler(AzureError)
async def storage_failed(request: Request, error: AzureError) -> JSONResponse:
    """Cosmos DB failed in one of the endpoints below."""
    log.error("Cosmos DB failed: %s", type(error).__name__)
    text = NOT_SIGNED_IN if isinstance(error, ClientAuthenticationError) else STORAGE_DOWN
    return JSONResponse({"text": text}, status_code=503)


@app.get("/api/conversations")
async def list_conversations() -> list[dict]:
    """The user's conversations, newest first."""
    found = await store.list_conversations(store.local_user_id())
    return [
        {"id": item["conversation_id"], "title": item["title"], "last_used_at": item["last_used_at"]} for item in found
    ]


@app.get("/api/conversations/{conversation_id}")
async def open_conversation(conversation_id: uuid.UUID) -> dict:
    """One conversation of the user, with the stars given to its answers."""
    user_id = store.local_user_id()
    conversation, turns = await store.load_conversation(user_id, str(conversation_id))
    if not conversation:
        raise HTTPException(404)
    stars = await store.read_ratings(user_id, [turn["id"] for turn in turns])
    shown_turns = []
    for turn in turns:
        shown = {name: turn[name] for name in ("question", "answer", "outcome", "sources")}
        shown["answer_id"] = turn["id"]
        shown["stars"] = stars.get(turn["id"])  # None if it isn't rated
        shown_turns.append(shown)
    return {
        "id": str(conversation_id),
        "title": conversation["title"],
        "summary": conversation["summary"],
        "turns": shown_turns,
    }


class Rating(BaseModel):
    answer_id: uuid.UUID
    stars: int = Field(ge=1, le=5, strict=True)


@app.post("/api/ratings", status_code=204)
async def rate(body: Rating) -> Response:
    """Save or change the stars of an answer."""
    if await store.save_rating(store.local_user_id(), str(body.answer_id), body.stars):
        return Response(status_code=204)
    return JSONResponse({"text": NOT_RATEABLE}, status_code=404)


# --- documents ---


@app.get("/api/documents/{source_type}/{path:path}")
async def document(source_type: str, path: str) -> FileResponse:
    """A sample document. Nothing outside the two sample folders."""
    if source_type not in SOURCES:
        raise HTTPException(404)
    folder = (DATA_DIR / source_type).resolve()
    file = (folder / path).resolve()  # without any ".."
    if not file.is_relative_to(folder) or not file.is_file():
        raise HTTPException(404)
    media_type = "text/plain" if file.suffix == ".md" else None  # None: FastAPI derives it from the name
    return FileResponse(file, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})
