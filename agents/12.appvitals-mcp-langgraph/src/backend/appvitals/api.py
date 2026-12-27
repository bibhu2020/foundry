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

from appvitals import collect, reports, schedule, store, views
from appvitals.catalog import App, get_apps
from appvitals.checks import clean_comment
from appvitals.clients import close_all
from appvitals.config import MAX_COMMENT_CHARS, MAX_REASON_CHARS, ROLE
from appvitals.schedule import log_error

ALLOWED_HOSTS = ("127.0.0.1:8200", "localhost:8200")

LOCKED = "Another AppVitals is collecting at the moment. Use that one, or stop it and wait 5 minutes."
REFRESHING = "This application is already being refreshed."
NEWER_DATA = "Newer data has arrived. Please look at it again."
REPORT_CHANGED = "Someone changed this report in the meantime. Please load it again."
WRONG_STATUS = "This isn't possible, because the report is {status}."
ONLY_SECURITY = "Only the security role can see this record."
NOT_KEPT = "This record is no longer kept."
STORAGE_DOWN = "The data isn't available at the moment. Try again in a minute."
NOT_SIGNED_IN = "Run `az login`, then try again."
UNKNOWN_ERROR = "Something went wrong. Check the backend log."

AppId = Annotated[str, Path(pattern=r"^[a-z0-9-]+$")]
Source = Annotated[str, Path(pattern=r"^[a-z0-9]+$")]
PeriodId = Annotated[str, Path(pattern=r"^\d{4}-(W\d{2}|\d{2})$")]
ReportId = Annotated[str, Path(pattern=r"^(weekly|monthly)_[a-z0-9-]+_v\d+$")]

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
    if isinstance(error, reports.ReportChanged):
        return JSONResponse({"text": REPORT_CHANGED}, status_code=409)
    if isinstance(error, reports.WrongStatus):
        return JSONResponse({"text": WRONG_STATUS.format(status=error.status)}, status_code=409)
    if isinstance(error, reports.WrongText):
        return JSONResponse({"text": f"{error.title}: {' '.join(error.problems)}"}, status_code=422)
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


# --- reports ---


class Version(Body):
    """The version of a report that the user has seen."""

    etag: str


class NewTexts(Version):
    """The texts of a reviewer, by key."""

    texts: dict[str, str]


class Withdrawal(Version):
    """Why a report is taken back."""

    reason: str = Field(min_length=1, max_length=MAX_REASON_CHARS)


class Stars(Body):
    """A rating."""

    stars: int = Field(ge=1, le=5)


async def find_report(period: str, report_id: str) -> dict:
    """A report, or 404."""
    report = await store.read_report(period, report_id)
    if report is None:
        raise HTTPException(404)
    return report


async def show_report(period: str, report_id: str) -> dict:
    """A report as the page needs it."""
    report = await find_report(period, report_id)
    user_id = await asyncio.to_thread(store.local_user_id)
    shown = {name: value for name, value in report.items() if not name.startswith("_")}
    return {**shown, "etag": report["_etag"], "stars": await store.read_stars(user_id, period, report_id)}


@app.get("/api/reports")
async def list_reports() -> list[dict]:
    """All reports without their content, newest first. Replaced drafts are left out."""
    names = ("period", "id", "kind", "organization", "version", "status", "created_at", "withdrawn_reason")
    found = []
    for report in await store.list_reports():
        if report["status"] != "replaced":
            found.append({name: report[name] for name in names})
    return found


@app.get("/api/reports/{period}/{report_id}")
async def open_report(period: PeriodId, report_id: ReportId) -> dict:
    return await show_report(period, report_id)


@app.post("/api/reports/{period}/{report_id}/texts")
async def save_report_texts(period: PeriodId, report_id: ReportId, body: NewTexts) -> dict:
    """Save the texts of a draft. Figures can't be changed."""
    await reports.save_texts(await find_report(period, report_id), body.etag, body.texts)
    return await show_report(period, report_id)


@app.post("/api/reports/{period}/{report_id}/approve")
async def approve_report(period: PeriodId, report_id: ReportId, body: Version) -> dict:
    """Approve the version that the reviewer has seen."""
    await reports.approve(await find_report(period, report_id), body.etag)
    return await show_report(period, report_id)


@app.post("/api/reports/{period}/{report_id}/withdraw")
async def withdraw_report(period: PeriodId, report_id: ReportId, body: Withdrawal) -> dict:
    """Take an approved report back."""
    await reports.withdraw(await find_report(period, report_id), body.etag, body.reason)
    return await show_report(period, report_id)


@app.post("/api/reports/{period}/{report_id}/correct")
async def correct_report(period: PeriodId, report_id: ReportId, body: Nothing) -> dict:
    """Start a corrected version of a withdrawn report."""
    new = await reports.correct(await find_report(period, report_id))
    return await show_report(period, new["id"])


@app.post("/api/reports/{period}/{report_id}/stars", status_code=204)
async def rate_report(period: PeriodId, report_id: ReportId, body: Stars) -> Response:
    """Rate an approved report. Rating again replaces the stars."""
    reports.require_status(await find_report(period, report_id), "approved")
    user_id = await asyncio.to_thread(store.local_user_id)
    item = {"id": f"stars_{period}_{report_id}", "user_id": user_id, "kind": "stars", "stars": body.stars}
    await store.save_feedback(item, store.now())
    return Response(status_code=204)
