"""Reads a source, assigns its records to applications, converts them, and saves them as snapshots."""

import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from mcp import Client

from appvitals import store
from appvitals.catalog import App, find_app, get_apps
from appvitals.checks import hide_email
from appvitals.config import (
    ATTEMPT_WAITS,
    COLLECT_SECONDS,
    MAX_PAGES,
    REFRESH_SECONDS,
    RETRY_MINUTES,
    SUSPICIOUS_SHARE,
)
from appvitals.convert import CONVERTERS
from appvitals.models import NEEDED_DATE, Field, Plan
from appvitals.plans import is_approved, load_plans

log = logging.getLogger(__name__)

NOT_APPROVED = "Plan not approved"
TOO_SLOW = "The source didn't answer in time"

# For each source, only one collection, refresh or decision at a time
source_locks = defaultdict(asyncio.Lock)
refreshing = set()  # IDs of applications


class SourceError(Exception):
    """A source can't be read. The reason is for the user, and never contains the answer of the source."""


class RecordError(Exception):
    """A record can't be converted."""

    def __init__(self, record: str, field: str):
        super().__init__(record, field)
        self.record = record
        self.field = field


class Changed(Exception):
    """Newer data has arrived since the user saw the page."""


class AlreadyRefreshing(Exception):
    """A second click."""


# --- reading a source ---


async def read_all(plan: Plan, ids: list[str] | None = None) -> list[dict]:
    """All records of a source, or those of some IDs. Half an answer is an error: it looks like fewer problems."""
    arguments = dict(plan.arguments)
    if ids:
        arguments[plan.ids_argument] = ids
    records = []
    try:
        async with Client(plan.server) as client:
            problem = await read_pages(client, plan, arguments, records)
    except Exception as error:  # noqa: BLE001 - a server that is down raises an ExceptionGroup
        log.warning("%s: %s while reading", plan.source, type(error).__name__)
        problem = "The source can't be reached"
    if problem:
        raise SourceError(problem)
    return records


async def read_pages(client: Client, plan: Plan, arguments: dict, records: list[dict]) -> str | None:
    """Add the records of all pages to the list. Returns the problem, if there is one.

    It must not raise it, because the client wraps each exception in an ExceptionGroup.
    """
    for _ in range(MAX_PAGES):
        answer = await client.call_tool(plan.tool, arguments)
        if answer.is_error:  # a failing tool raises nothing
            return "The source reported an error"
        content = answer.structured_content
        page = content.get(plan.records_at) if isinstance(content, dict) else None
        if not isinstance(page, list) or not all(isinstance(record, dict) for record in page):
            return "The answer has an unknown structure"
        records.extend(page)
        next_page = content.get(plan.next_page_at)
        if not next_page:
            return None
        arguments[plan.page_argument] = next_page
    return "The answer has too many pages"


async def read_with_attempts(plan: Plan, ids: list[str] | None = None, waits: tuple = ATTEMPT_WAITS) -> list[dict]:
    """Try again after each of these waits, in seconds."""
    for wait in waits:
        try:
            return await read_all(plan, ids)
        except SourceError:
            await asyncio.sleep(wait)
    return await read_all(plan, ids)


# --- from the answer to records ---


@dataclass
class Prepared:
    """The records of one application, ready to be saved."""

    received: list[dict]
    records: list[dict]
    count: int  # for web: the number of issues
    hash: str
    missing: list[str]  # SLOs or websites of the catalog without a result
    incomplete: list[dict]  # records without the date that a score needs


def split_by_app(plan: Plan, answer: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    """The records of each application, and those that belong to none."""
    by_app = {}
    unknown = []
    for record in answer:
        catalog_id = record.get(plan.catalog_id_from)
        app_id = None if is_empty(catalog_id) else find_app(get_apps(), plan.source, str(catalog_id), plan.match)
        if app_id:
            by_app.setdefault(app_id, []).append(record)
        else:
            unknown.append(record)
    return by_app, unknown


def is_empty(value) -> bool:
    """Whether a source gave no value."""
    return value is None or (isinstance(value, str) and not value.strip())


def convert_fields(fields: dict[str, Field], record: dict, record_id: str) -> dict:
    """Our fields of a record, or of an item inside it."""
    converted = {}
    for name, field in fields.items():
        value = record.get(field.from_)
        if is_empty(value):
            if not field.optional:
                raise RecordError(record_id, name)
            converted[name] = None
            continue
        try:
            converted[name] = CONVERTERS[field.convert](value)
        except (ValueError, OverflowError):
            raise RecordError(record_id, name) from None  # the value itself must not get into a log
    return converted


def convert_record(plan: Plan, record: dict) -> dict:
    """One record in our format."""
    record_id = hide_email(str(record.get(plan.fields["id"].from_)))
    converted = convert_fields(plan.fields, record, record_id)
    converted["catalog_id"] = str(record[plan.catalog_id_from])
    if plan.items:
        found = record.get(plan.items.records_at)
        if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
            raise RecordError(record_id, plan.items.records_at)
        items = {}  # by ID, so that each counts once
        for item in found:
            converted_item = convert_fields(plan.items.fields, item, record_id)
            items[converted_item["id"]] = converted_item
        converted["items"] = sorted(items.values(), key=lambda item: item["id"])
    return converted


def without_duplicates(plan: Plan, records: list[dict]) -> list[dict]:
    """Each record once, the last one of the answer. Sorted, so that another order isn't a change."""
    found = {}
    for record in records:
        key = tuple(record[name] for name in plan.duplicate_key)
        if None in key:  # such as a vulnerability without a CVE number
            key = ("id", record["id"])
        found[key] = record
    return sorted(found.values(), key=lambda record: record["id"])


def keep_listed(plan: Plan, record: dict) -> dict:
    """The record as received, but only with the fields that the plan names, and without email addresses."""
    names = [plan.catalog_id_from] + [field.from_ for field in plan.fields.values()]
    kept = keep_fields(record, names)
    if plan.items:
        item_names = [field.from_ for field in plan.items.fields.values()]
        items = record.get(plan.items.records_at)
        if isinstance(items, list):
            kept[plan.items.records_at] = [keep_fields(item, item_names) for item in items if isinstance(item, dict)]
    return kept


def keep_fields(record: dict, names: list[str]) -> dict:
    """These fields of a record. Lists and objects are left out, because they could hold anything."""
    kept = {}
    for name in names:
        value = record.get(name)
        if isinstance(value, str):
            kept[name] = hide_email(value)
        elif value is None or isinstance(value, int | float):
            kept[name] = value
    return kept


def prepare(plan: Plan, app: App, received: list[dict]) -> Prepared:
    """Convert the records of one application. Raises RecordError if one can't be converted."""
    records = without_duplicates(plan, [convert_record(plan, record) for record in received])
    count = len(records)
    if plan.items:
        count = sum(len(record["items"]) for record in records)
    return Prepared(
        received=[keep_listed(plan, record) for record in received],
        records=records,
        count=count,
        hash=hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest(),
        missing=find_missing(plan, app, records),
        incomplete=find_incomplete(plan, app, records),
    )


def find_missing(plan: Plan, app: App, records: list[dict]) -> list[str]:
    """SLOs and websites without a result. A missing scan must not look like a perfect one."""
    if plan.kind not in ("slo_day", "web_scan"):
        return []  # no incidents, for example, is a good result
    found = {record["catalog_id"].lower() for record in records}
    return [catalog_id for catalog_id in app.source_ids[plan.source] if catalog_id.lower() not in found]


def find_incomplete(plan: Plan, app: App, records: list[dict]) -> list[dict]:
    """Records without the date that a score needs."""
    needed = NEEDED_DATE.get(plan.kind)
    if needed is None:
        return []
    incomplete = []
    for record in records:
        costs_no_points = plan.kind == "vulnerability" and record["severity"] not in ("critical", "high")
        if record.get(needed) is None and not costs_no_points:
            incomplete.append({"app_id": app.id, "record": record["id"], "field": needed})
    return incomplete


# --- one collection ---


async def collect_source(plan: Plan, now: datetime, waits: tuple = ATTEMPT_WAITS) -> list[str]:
    """Read a source for all applications. Returns those with new data."""
    async with source_locks[plan.source]:
        started = time.monotonic()
        state = await store.read_source_state(plan.source)
        if not is_approved(plan.source):
            await note_not_approved(state, now)
            return []

        collection = f"{plan.source}_{now:%Y%m%dT%H%M%S}"
        try:
            async with asyncio.timeout(COLLECT_SECONDS):
                answer = await read_with_attempts(plan, waits=waits)
        except (SourceError, TimeoutError) as error:
            reason = str(error) if isinstance(error, SourceError) else TOO_SLOW
            state["failure"] = {"at": now.isoformat(), "reason": reason}
            state["next_try_at"] = (now + timedelta(minutes=RETRY_MINUTES)).isoformat()
            await store.save_source_state(state)
            await save_run(collection, now, started, "failed", {})
            return []

        by_app, unknown = split_by_app(plan, answer)
        prepared, errors = prepare_all(plan, by_app)
        await store.save_unknown(plan.source, [keep_listed(plan, record) for record in unknown], now)
        await drop_waiting(state)
        note_completed(state, prepared, errors, now)
        counts = {"records": len(answer), "unknown": len(unknown), "errors": len(errors), "changed": 0}

        if is_suspicious(state, prepared):
            await save_waiting(plan, state, prepared, collection, now)
            await store.save_source_state(state)
            await save_run(collection, now, started, "waiting", counts)
            return []

        state["rejected"] = False
        changed = []
        for app_id, result in prepared.items():
            if await save_used(plan, state, app_id, result, collection, now):
                changed.append(app_id)
        # The state is saved last. If the program stops before, the source is still due
        await store.save_source_state(state)
        await save_run(collection, now, started, "used", {**counts, "changed": len(changed)})
        return changed


async def note_not_approved(state: dict, now: datetime) -> None:
    """Save this failure once. Such a source is due every minute."""
    if state["failure"] is None or state["failure"]["reason"] != NOT_APPROVED:
        state["failure"] = {"at": now.isoformat(), "reason": NOT_APPROVED}
        await store.save_source_state(state)


async def save_run(collection: str, now: datetime, started: float, outcome: str, counts: dict) -> None:
    """Note in the log how the collection went."""
    seconds = round(time.monotonic() - started, 1)
    await store.save_run(collection, "collection", now, {"seconds": seconds, "outcome": outcome, "counts": counts})


def prepare_all(plan: Plan, by_app: dict[str, list[dict]]) -> tuple[dict[str, Prepared], list[dict]]:
    """The records of all applications to which the source applies, and the errors.

    An application with an error isn't among the prepared ones. It keeps its old data, and becomes stale by itself.
    """
    prepared = {}
    errors = []
    for app in get_apps().values():
        if app.source_ids.get(plan.source) is None:
            continue
        try:
            prepared[app.id] = prepare(plan, app, by_app.get(app.id, []))
        except RecordError as error:
            errors.append({"app_id": app.id, "record": error.record, "field": error.field})
    return prepared, errors


def note_completed(state: dict, prepared: dict[str, Prepared], errors: list[dict], now: datetime) -> None:
    """Write into the state that the source was read, and what is wrong with its records."""
    state["completed_at"] = now.isoformat()
    state["forced"] = False
    state["next_try_at"] = None
    state["failure"] = None
    state["errors"] = errors
    state["missing"] = []
    state["incomplete"] = []
    for app_id, result in prepared.items():
        state["missing"] += [{"app_id": app_id, "catalog_id": catalog_id} for catalog_id in result.missing]
        state["incomplete"] += result.incomplete


def is_suspicious(state: dict, prepared: dict[str, Prepared]) -> bool:
    """Whether more than half of the applications that had records now have none."""
    had, empty = count_empty(state, prepared)
    return empty > SUSPICIOUS_SHARE * had


def count_empty(state: dict, prepared: dict[str, Prepared]) -> tuple[int, int]:
    """How many applications had records, and how many of them have none any more."""
    had = [app_id for app_id, app in state["apps"].items() if app["count"] > 0]
    empty = [app_id for app_id in had if app_id in prepared and prepared[app_id].count == 0]
    return len(had), len(empty)


def make_snapshot(
    plan: Plan, app_id: str, result: Prepared, collection: str, now: datetime, status: str, used_from: str | None
) -> dict:
    """A snapshot as it is stored."""
    return {
        "id": collection,
        "app_id": app_id,
        "source": plan.source,
        "collection": collection,
        "status": status,
        "collected_at": now.isoformat(),
        "used_from": used_from,
        "received": result.received,
        "records": result.records,
        "hash": result.hash,
        "count": result.count,
    }


async def save_used(plan: Plan, state: dict, app_id: str, result: Prepared, collection: str, now: datetime) -> bool:
    """Save a snapshot if the records are new, or if it is the first of the day. Returns whether they are new."""
    if result.missing:
        return False  # counts as not read
    today = now.date().isoformat()
    old = state["apps"].get(app_id)
    is_new = old is None or old["hash"] != result.hash
    if is_new or old["saved_on"] != today:
        await store.save_snapshot(make_snapshot(plan, app_id, result, collection, now, "used", now.isoformat()))
    state["apps"][app_id] = {
        "read_at": now.isoformat(),
        "saved_on": today,
        "hash": result.hash,
        "count": result.count,
    }
    return is_new


# --- data that waits for a person ---


async def save_waiting(plan: Plan, state: dict, prepared: dict[str, Prepared], collection: str, now: datetime) -> None:
    """Save suspicious data without using it."""
    for app_id, result in prepared.items():
        if not result.missing:
            await store.save_snapshot(make_snapshot(plan, app_id, result, collection, now, "waiting", None))
    had, empty = count_empty(state, prepared)
    state["waiting"] = {"collection": collection, "at": now.isoformat(), "had": had, "empty": empty}


async def drop_waiting(state: dict) -> None:
    """Newer data has arrived, so nobody needs to decide about the old data any more."""
    if state["waiting"]:
        for snapshot in await store.waiting_snapshots(state["waiting"]["collection"]):
            await store.save_snapshot({**snapshot, "status": "dropped"})
    state["waiting"] = None


async def decide(source: str, collection: str, accept: bool, now: datetime) -> list[str]:
    """Accept or reject waiting data. Returns the applications with new data.

    If the program stops halfway, the data still waits, and the next decision handles the rest.
    """
    async with source_locks[source]:
        store.require_lock()
        state = await store.read_source_state(source)
        if state["waiting"] is None or state["waiting"]["collection"] != collection:
            raise Changed
        accepted = []
        for snapshot in await store.waiting_snapshots(collection):
            if not accept:
                await store.save_snapshot({**snapshot, "status": "rejected"})
                continue
            await store.save_snapshot({**snapshot, "status": "used", "used_from": now.isoformat()})
            state["apps"][snapshot["app_id"]] = {
                "read_at": snapshot["collected_at"],
                "saved_on": now.date().isoformat(),
                "hash": snapshot["hash"],
                "count": snapshot["count"],
            }
            accepted.append(snapshot["app_id"])
        state["waiting"] = None
        state["rejected"] = not accept
        await store.save_source_state(state)
        return accepted


# --- refreshing one application ---


async def refresh_app(app_id: str, now: datetime) -> dict[str, str]:
    """Read all sources of one application at the same time. Returns what happened, for each source."""
    if app_id in refreshing:
        raise AlreadyRefreshing
    store.require_lock()
    app = get_apps()[app_id]
    plans = load_plans()
    sources = [source for source, ids in app.source_ids.items() if ids is not None]
    refreshing.add(app_id)
    try:
        outcomes = await asyncio.gather(*(refresh_source(source, plans.get(source), app, now) for source in sources))
    finally:
        refreshing.discard(app_id)
    return dict(zip(sources, outcomes, strict=True))


async def refresh_source(source: str, plan: Plan | None, app: App, now: datetime) -> str:
    """Read one source for one application: done, busy, waiting, checking or failed."""
    if source_locks[source].locked():
        return "busy"
    async with source_locks[source]:
        if plan is None or not is_approved(source):
            return "failed"
        state = await store.read_source_state(source)
        if state["waiting"]:
            return "waiting"
        try:
            async with asyncio.timeout(REFRESH_SECONDS):
                answer = await read_with_attempts(plan, ids=app.source_ids[source])
            by_app, _ = split_by_app(plan, answer)
            result = prepare(plan, app, by_app.get(app.id, []))
        except (SourceError, TimeoutError, RecordError):
            return "failed"

        old = state["apps"].get(app.id)
        if old and old["count"] > 0 and result.count == 0:
            # One application isn't enough to tell whether the source is broken. The next collection decides
            state["forced"] = True
            await store.save_source_state(state)
            return "checking"
        if result.missing:
            return "failed"
        await save_used(plan, state, app.id, result, f"{source}_{now:%Y%m%dT%H%M%S}", now)
        await store.save_source_state(state)
        return "done"
