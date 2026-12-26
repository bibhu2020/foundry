"""The backend for the web app. It listens on this computer only.

uvicorn aica.api:app --host 127.0.0.1 --port 8100
"""

import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated, get_args

import openai
from azure.core.exceptions import AzureError, ClientAuthenticationError
from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from aica import reports, store
from aica.catalog import INTENT_IDS
from aica.clients import close_all
from aica.figures import previous, week_of, week_start
from aica.models import Intent, Level, Mood, Outcome
from aica.source import BOTS

ALLOWED_HOSTS = ("127.0.0.1:8100", "localhost:8100")
SCOPE = "real"
NEEDS_ATTENTION = ["held", "set_aside", "removed"]

CANT_REBUILD = (
    "Some conversations of this week no longer exist. A new report would show figures that are too low, "
    "so the old one stays."
)
CHANGED = "This conversation has changed in the meantime. Please check it again."
STORAGE_DOWN = "The data isn't available at the moment. Try again in a minute."
MODEL_BUSY = "The AI model is busy. Try again in a minute."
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
}

Week = Annotated[str, Path(pattern=r"^\d{4}-W\d{2}$")]
Key = Annotated[str, Path(pattern=r"^[a-z-]+_[A-Za-z0-9-]+$")]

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
    return {"week": week, **shown, **await reports.report_state(report)}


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


class ReviewedLabels(BaseModel):
    """What a person can correct. Everything else stays as it is stored. Step 6 adds feedback, buying and answers."""

    intent: Intent
    outcome: Outcome
    mood: Mood
    frustration: Level
    wrongly_declined: bool
    wrongly_redirected: bool


class Review(BaseModel):
    """A review of the version with this etag."""

    etag: str
    labels: ReviewedLabels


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
        labels = record["labels"] | body.labels.model_dump()
        if await store.save_review(record, labels, store.local_user_id()):
            return Response(status_code=204)
    return JSONResponse({"text": CHANGED}, status_code=409)
