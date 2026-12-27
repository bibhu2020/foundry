"""The backend for the web app. It listens on this computer only.

uvicorn appvitals.api:app --host 127.0.0.1 --port 8200
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Literal

import openai
from azure.core.exceptions import AzureError, ClientAuthenticationError
from fastapi import FastAPI, HTTPException, Path, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from appvitals import collect, schedule, store, views
from appvitals.catalog import App, get_apps
from appvitals.checks import clean_comment
from appvitals.clients import close_all
from appvitals.config import MAX_COMMENT_CHARS, ROLE
from appvitals.schedule import log_error

ALLOWED_HOSTS = ("127.0.0.1:8200", "localhost:8200")

LOCKED = "Another AppVitals is collecting at the moment. Use that one, or stop it and wait 5 minutes."
REFRESHING = "This application is already being refreshed."
NEWER_DATA = "Newer data has arrived. Please look at it again."
ONLY_SECURITY = "Only the security role can see this record."
NOT_KEPT = "This record is no longer kept."
STORAGE_DOWN = "The data isn't available at the moment. Try again in a minute."
NOT_SIGNED_IN = "Run `az login`, then try again."
UNKNOWN_ERROR = "Something went wrong. Check the backend log."

AppId = Annotated[str, Path(pattern=r"^[a-z0-9-]+$")]
Source = Annotated[str, Path(pattern=r"^[a-z0-9]+$")]

logging.basicConfig(format="%(levelname)s: %(message)s")
log = logging.getLogger("appvitals")
log.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the loop with the server. A wrong catalog stops the start, and the message says what is wrong."""
    get_apps()
    loop = asyncio.create_task(schedule.run_loop())
    yield
    loop.cancel()
    with suppress(asyncio.CancelledError):
        await loop
    await schedule.stop_tasks()
    try:
        await store.release_lock()
    except AzureError as error:  # the database is down. The lock expires by itself
        log_error(error)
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
    """What the user can do about an error."""
    if isinstance(error, store.NoLock):
        return JSONResponse({"text": LOCKED}, status_code=409)
    if isinstance(error, collect.AlreadyRefreshing):
        return JSONResponse({"text": REFRESHING}, status_code=409)
    if isinstance(error, collect.Changed):
        return JSONResponse({"text": NEWER_DATA}, status_code=409)
    log_error(error)
    if isinstance(error, (ClientAuthenticationError, openai.AuthenticationError)):
        return JSONResponse({"text": NOT_SIGNED_IN}, status_code=503)
    if isinstance(error, AzureError):
        return JSONResponse({"text": STORAGE_DOWN}, status_code=503)
    return JSONResponse({"text": UNKNOWN_ERROR}, status_code=500)


class Body(BaseModel):
    """What the browser sends. Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")


def find_app(app_id: str) -> App:
    """An application of the catalog, or 404."""
    if app_id not in get_apps():
        raise HTTPException(404)
    return get_apps()[app_id]


# --- pages ---


@app.get("/api/me")
async def me() -> dict:
    """The simulated role, and whether this program collects."""
    return {"role": ROLE, "has_lock": store.has_lock()}


@app.get("/api/portfolio")
async def open_portfolio() -> dict:
    return await views.portfolio(ROLE, store.now())


@app.get("/api/reliability")
async def open_reliability() -> dict:
    return await views.reliability(ROLE, store.now())


@app.get("/api/compliance")
async def open_compliance() -> dict:
    return await views.compliance(ROLE, store.now())


@app.get("/api/changes")
async def open_changes() -> dict:
    return await views.changes(ROLE, store.now())


@app.get("/api/quality")
async def open_quality() -> dict:
    return await views.quality(ROLE, store.now())


@app.get("/api/apps/{app_id}")
async def open_app(app_id: AppId) -> dict:
    return await views.application(find_app(app_id), ROLE, store.now())


@app.get("/api/records/{app_id}/{source}/{record:path}")
async def open_record(app_id: AppId, source: Source, record: str):
    """One record. Vulnerabilities are only for the security role."""
    found_app = find_app(app_id)
    if source == views.SECRET_SOURCE and ROLE != "security":
        return JSONResponse({"text": ONLY_SECURITY}, status_code=403)
    shown = await views.record(found_app, source, record, ROLE)
    if shown is None:
        return JSONResponse({"text": NOT_KEPT}, status_code=404)
    return shown


# --- actions ---


class Nothing(Body):
    """An empty body. It makes sure that the request is JSON, which a form on another website can't send."""


class Decision(Body):
    """What to do with waiting data. `collection` says which one the user has seen."""

    collection: str
    accept: bool


class WrongScore(Body):
    """A score that seems wrong to a user."""

    score: Literal["reliability", "sla", "security", "web", "overall"]
    comment: str = Field(min_length=1, max_length=MAX_COMMENT_CHARS)


@app.post("/api/apps/{app_id}/refresh")
async def refresh(app_id: AppId, body: Nothing) -> dict:
    """Read all sources of one application now."""
    find_app(app_id)
    outcomes = await collect.refresh_app(app_id, store.now())
    await schedule.update_results([app_id], store.now())
    return outcomes


@app.post("/api/quality/{source}/decision", status_code=204)
async def decide(source: Source, body: Decision) -> Response:
    """Use or reject the data that waits."""
    if all(source not in found.source_ids for found in get_apps().values()):
        raise HTTPException(404)
    app_ids = await collect.decide(source, body.collection, body.accept, store.now())
    await schedule.update_results(app_ids, store.now())
    views.clear_cache()  # also after a rejection
    return Response(status_code=204)


@app.post("/api/apps/{app_id}/wrong-score", status_code=204)
async def report_wrong_score(app_id: AppId, body: WrongScore) -> Response:
    """Save the comment with a copy of the score. Only the developers read it."""
    find_app(app_id)
    now = store.now()
    result = await store.latest_result(app_id, now.date().isoformat())
    item = {
        "id": f"score_{app_id}_{now:%Y%m%dT%H%M%S%f}",
        "user_id": await asyncio.to_thread(store.local_user_id),
        "kind": "wrong_score",
        "app_id": app_id,
        "score": body.score,
        "comment": clean_comment(body.comment),
        "copy": copy_score(result, body.score) if result else None,
    }
    await store.save_feedback(item, now)
    return Response(status_code=204)


def copy_score(result: dict, name: str) -> dict:
    """The score as the user saw it, without the records behind it."""
    if name == "overall":
        return {**result["overall"], "date": result["id"], "rules_version": result["rules_version"]}
    score = result["scores"][name]
    parts = []
    for part in score["parts"]:
        lost = [{key: value for key, value in line.items() if key != "records"} for line in part["lost"]]
        parts.append({**part, "lost": lost})
    return {**score, "parts": parts}
