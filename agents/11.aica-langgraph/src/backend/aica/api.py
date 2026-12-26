"""The backend for the web app. It listens on this computer only.

uvicorn aica.api:app --host 127.0.0.1 --port 8100
"""

import asyncio
import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated, Literal, get_args

import openai
from azure.core.exceptions import AzureError, ClientAuthenticationError
from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from aica import chat, leads, reports, store
from aica.catalog import INTENT_IDS, PRODUCT_IDS, PRODUCT_NAMES
from aica.clients import close_all
from aica.config import CHAT_HISTORY, CHAT_MAX_CONVERSATIONS, MAX_QUESTION_CHARS
from aica.figures import previous, week_of, week_start
from aica.masking import MaskingError, mask_text
from aica.models import FeedbackType, Intent, Level, Mood, Outcome, Product, Severity, Signal
from aica.source import BOTS

ALLOWED_HOSTS = ("127.0.0.1:8100", "localhost:8100")
SCOPE = "real"
NEEDS_ATTENTION = ["held", "set_aside", "removed"]
MAX_ANSWER_CHARS = 10_000

CANT_REBUILD = (
    "Some conversations of this week no longer exist. A new report would show figures that are too low, "
    "so the old one stays."
)
CHANGED = "This conversation has changed in the meantime. Please check it again."
STORAGE_DOWN = "The data isn't available at the moment. Try again in a minute."
MODEL_BUSY = "The AI model is busy. Try again in a minute."
NOT_SAVED = "The rating couldn't be saved. Try again later."
NOT_SIGNED_IN = "Run `az login`, then try again."
UNKNOWN_ERROR = "Something went wrong. Check the backend log."
WAITS_FOR_MONDAY = "The report for {week} is written after Monday 01:00 UTC."
WAITS_FOR_PAUSE = "The report for {week} waits, because collecting is paused at the cost limit."
WAITS_FOR_RUN = "There is no report for {week} yet. It is written at the end of the next complete run."

# What a person can choose in a review
CHOICES = {
    "intent": INTENT_IDS,
    "outcome": get_args(Outcome),
    "mood": get_args(Mood),
    "frustration": get_args(Level),
    "product": PRODUCT_IDS,
    "type": get_args(FeedbackType),
    "severity": get_args(Severity),
}

WEEK_PATTERN = r"^\d{4}-W\d{2}$"
KEY_PATTERN = r"^[a-z-]+_[A-Za-z0-9-]+$"
Week = Annotated[str, Path(pattern=WEEK_PATTERN)]
Key = Annotated[str, Path(pattern=KEY_PATTERN)]

logging.basicConfig(format="%(levelname)s: %(message)s")
log = logging.getLogger("aica")
log.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Close the Azure clients when the server stops."""
    yield
    await close_all()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def only_local(request: Request, call_next) -> Response:
    """Refuse other websites. Only our web server calls this API, and it never sends an Origin."""
    if request.headers.get("host") not in ALLOWED_HOSTS or "origin" in request.headers:
        return Response(status_code=403)
    try:
        return await call_next(request)
    except Exception as error:  # noqa: BLE001 - the web server would log its message, which can hold text
        return explain_error(error)


def explain_error(error: Exception) -> JSONResponse:
    """What the user can do about an error. Logs its type and where it happened, but not its message."""
    place = "".join(traceback.format_tb(error.__traceback__)[-3:])
    log.error("%s\n%s", type(error).__name__, place)
    if isinstance(error, (ClientAuthenticationError, openai.AuthenticationError)):
        return JSONResponse({"text": NOT_SIGNED_IN}, status_code=503)
    if isinstance(error, AzureError):
        return JSONResponse({"text": STORAGE_DOWN}, status_code=503)
    if isinstance(error, (openai.RateLimitError, openai.APIConnectionError, openai.InternalServerError)):
        return JSONResponse({"text": MODEL_BUSY}, status_code=503)
    return JSONResponse({"text": UNKNOWN_ERROR}, status_code=500)


# --- status ---


@app.get("/api/status")
async def status() -> dict:
    """What needs a person's attention, for the line on every page."""
    pause = await store.read_pause(SCOPE)
    last_run = await store.last_run(SCOPE)
    deletions = []
    for bot in BOTS:
        waiting = await store.read_deletion(SCOPE, bot)
        if waiting and not waiting["confirmed"]:
            deletions.append({"bot": bot, "missing": waiting["missing"], "stored": waiting["stored"]})
    attention = []
    for record in await store.list_by_status(NEEDS_ATTENTION, BOTS):
        attention.append({"key": record["conversation_key"], "status": record["status"], "reason": record["reason"]})
    return {
        "last_run": last_run["finished_at"] if last_run else None,
        "paused_since": pause["since"] if pause else None,
        "deletions": deletions,
        "attention": attention,
        "review_count": len(await store.list_by_status(["review"], BOTS)),
    }


# --- reports ---


async def why_waiting(existing: set[str]) -> str | None:
    """Why there is no report for last week. None if there is one."""
    week = previous(week_of(store.now()))
    if week in existing:
        return None
    if store.now() < reports.due_time(week):
        return WAITS_FOR_MONDAY.format(week=week)
    if await store.read_pause(SCOPE):
        return WAITS_FOR_PAUSE.format(week=week)
    return WAITS_FOR_RUN.format(week=week)


@app.get("/api/reports")
async def list_reports() -> dict:
    """The weeks that have a report, newest first."""
    found = []
    for report in await store.list_reports():
        start = week_start(report["id"])
        end = start + timedelta(days=6)
        found.append({"week": report["id"], "start": start, "end": end, "created_at": report["created_at"]})
    return {"reports": found, "waiting": await why_waiting({report["week"] for report in found})}


async def show_report(week: str) -> dict:
    """A report as the page needs it."""
    report = await store.read_report(week)
    if not report:
        raise HTTPException(404)
    shown = {name: report[name] for name in ("created_at", "figures", "changes", "texts", "left_out_texts")}
    stars = await store.read_stars(store.local_user_id(), "report", week)
    return {"week": week, "products": PRODUCT_NAMES, "stars": stars, **shown, **await reports.report_state(report)}


@app.get("/api/reports/{week}")
async def open_report(week: Week) -> dict:
    """One report, and whether its week has changed since."""
    return await show_report(week)


@app.post("/api/reports/{week}/rebuild")
async def rebuild(week: Week) -> dict:
    """Write a report again, from the results as they are now."""
    report = await store.read_report(week)
    if not report:
        raise HTTPException(404)
    state = await reports.report_state(report)
    if not state["can_rebuild"]:
        return JSONResponse({"text": CANT_REBUILD}, status_code=409)
    await reports.create_report(week)
    return await show_report(week)


# --- conversations ---


def show_record(record: dict) -> dict:
    """The fields of a record that the page needs. Not who reviewed it."""
    names = ("conversation_key", "bot", "status", "reason", "ended_at", "week", "labels")
    return {name: record[name] for name in names} | {"reviewed": bool(record["reviewed_by"])}


@app.get("/api/conversations/{key}")
async def open_conversation(key: Key) -> dict:
    """The masked messages of a conversation, and its result."""
    record = await store.read_record(key)
    if not record:
        raise HTTPException(404)
    transcript = await store.read_transcript(key)
    return {
        "record": show_record(record),
        "messages": transcript["messages"] if transcript else None,
        "etag": record["_etag"],
        "choices": CHOICES,
        "products": PRODUCT_NAMES,
    }


@app.post("/api/conversations/{key}/remove", status_code=204)
async def remove_conversation(key: Key) -> Response:
    """Delete everything about a conversation, because someone saw personal data in it."""
    if not await store.read_record(key):
        raise HTTPException(404)
    await store.remove_conversation(key)
    log.info("Removed %s", key)
    return Response(status_code=204)


# --- reviews ---


class ReviewedFeedback(BaseModel):
    """A feedback item that stays, perhaps corrected. Its text comes from the stored record."""

    number: int  # its position in the stored list, from 0
    product: Product
    type: FeedbackType
    severity: Severity


class ReviewedLabels(BaseModel):
    """What a person can correct. Everything else stays as it is stored.

    What isn't in a list any more is deleted. Claims and topics are given by their position in the stored list.
    """

    intent: Intent
    outcome: Outcome
    mood: Mood
    frustration: Level
    wrongly_declined: bool
    wrongly_redirected: bool
    feedback: list[ReviewedFeedback]
    signals: list[Signal]
    unsupported: list[int]
    missing_topics: list[int]


class Review(BaseModel):
    """A review of the version with this etag."""

    etag: str
    labels: ReviewedLabels


def keep(items: list[dict], numbers: list[int]) -> list[dict]:
    """The items at these positions."""
    return [item for number, item in enumerate(items) if number in numbers]


def apply_review(record: dict, reviewed: ReviewedLabels) -> dict:
    """The stored labels with the corrections. Nothing can be added, and no text comes from the browser."""
    names = {"intent", "outcome", "mood", "frustration", "wrongly_declined", "wrongly_redirected"}
    labels = record["labels"] | reviewed.model_dump(include=names)

    corrections = {item.number: item.model_dump(exclude={"number"}) for item in reviewed.feedback}
    feedback = []
    for number, item in enumerate(labels["feedback"]):
        if number in corrections:
            feedback.append(item | corrections[number])
    labels["feedback"] = feedback

    if labels["buying"]:
        signals = [signal for signal in labels["buying"]["signals"] if signal in reviewed.signals]
        score = leads.score(signals) if record["may_contact"] else None
        labels["buying"] = labels["buying"] | {"signals": signals, "score": score} if signals else None

    if labels["answers"]:
        labels["answers"] = labels["answers"] | {
            "unsupported": keep(labels["answers"]["unsupported"], reviewed.unsupported),
            "missing_topics": keep(labels["answers"]["missing_topics"], reviewed.missing_topics),
        }
    return labels


@app.get("/api/reviews")
async def list_reviews() -> list[dict]:
    """The uncertain results, oldest first."""
    return [show_record(record) for record in await store.list_by_status(["review"], BOTS)]


@app.post("/api/reviews/{key}", status_code=204)
async def review(key: Key, body: Review) -> Response:
    """Confirm or correct a result. It counts from now on."""
    record = await store.read_record(key)
    if not record:
        raise HTTPException(404)
    if record["_etag"] == body.etag and record["status"] == "review":
        labels = apply_review(record, body.labels)
        if await store.save_review(record, labels, store.local_user_id()):
            return Response(status_code=204)
    return JSONResponse({"text": CHANGED}, status_code=409)


# --- leads ---


def is_lead(record: dict) -> bool:
    """Whether the customer agreed to be contacted. Checked here too, so that no query can show too much."""
    if record["status"] != "counted" or record["may_contact"] is not True:
        return False
    buying = record["labels"]["buying"]
    return bool(buying) and buying["score"] is not None


@app.get("/api/leads")
async def list_leads() -> list[dict]:
    """The customers who want to buy and may be contacted, highest score first."""
    found = []
    for record in await store.list_leads(BOTS):
        if not is_lead(record):
            continue
        buying = record["labels"]["buying"]
        lead = {name: buying[name] for name in ("company", "score", "signals", "competitors")}
        lead |= {"product": PRODUCT_NAMES[buying["product"]], "key": record["conversation_key"]}
        found.append(lead | {"ended_at": record["ended_at"]})
    return sorted(found, key=lambda lead: (lead["score"], lead["ended_at"]), reverse=True)


# --- chat ---


class Turn(BaseModel):
    """An earlier question and its answer. Only the page remembers them."""

    question: str
    answer: str


class Question(BaseModel):
    """What a manager asks."""

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    history: list[Turn] = Field(max_length=CHAT_HISTORY)


@app.post("/api/chat")
async def ask_chat(body: Question) -> dict:
    """Answer a question about the analyzed conversations. Nothing is saved."""
    found = await chat.answer(body.question, [turn.model_dump() for turn in body.history])
    return found | {"products": PRODUCT_NAMES}


# --- ratings ---


class ReportRating(BaseModel):
    """Stars for all four texts of a week."""

    kind: Literal["report"]
    target: str = Field(pattern=WEEK_PATTERN)
    stars: int = Field(ge=1, le=5)


class AnswerRating(BaseModel):
    """Stars for an answer of the chat, with a copy of it, because the chat saves nothing."""

    kind: Literal["answer"]
    target: str = Field(pattern=r"^[0-9a-f]{32}$")  # its answer_id
    stars: int = Field(ge=1, le=5)
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    answer: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    conversation_keys: list[Annotated[str, Field(pattern=KEY_PATTERN)]] = Field(max_length=CHAT_MAX_CONVERSATIONS)


async def check_target(body: ReportRating | AnswerRating) -> None:
    """404 if the report, or a conversation behind the answer, is gone.

    A rating keeps a copy of the answer, and a deletion that has already happened wouldn't reach it.
    """
    if body.kind == "report":
        if not await store.read_report(body.target):
            raise HTTPException(404)
        return
    for record in await asyncio.gather(*[store.read_record(key) for key in body.conversation_keys]):
        if not record or record["status"] == "removed":
            raise HTTPException(404)


@app.post("/api/ratings", status_code=204)
async def rate(body: Annotated[ReportRating | AnswerRating, Field(discriminator="kind")]) -> Response:
    """Save the stars. A manager might type a name, so question and answer are masked first."""
    try:
        await check_target(body)
        rating = {"question": None, "answer": None, "conversation_keys": []} | body.model_dump()
        if body.kind == "answer":
            rating["question"], rating["answer"] = await asyncio.gather(
                mask_text(body.question), mask_text(body.answer)
            )
        await store.save_rating(store.local_user_id(), rating)
    except ClientAuthenticationError:
        raise  # the page then says how to sign in
    except (MaskingError, AzureError) as error:
        log.error("Rating not saved: %s", type(error).__name__)
        return JSONResponse({"text": NOT_SAVED}, status_code=503)
    return Response(status_code=204)
