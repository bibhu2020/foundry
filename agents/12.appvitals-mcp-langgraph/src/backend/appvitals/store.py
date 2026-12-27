"""Everything that reads or writes the database, and the lock."""

import base64
import calendar
import json
import secrets
from datetime import UTC, datetime, timedelta

from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from appvitals.clients import cosmos_db, credential
from appvitals.config import (
    KEEP_RESULT_MONTHS,
    KEEP_RUN_DAYS,
    KEEP_SNAPSHOT_DAYS,
    KEEP_UNKNOWN_DAYS,
    LOCK_MINUTES,
    MAX_UNKNOWN,
)

snapshots = cosmos_db.get_container_client("appvitals-snapshots")
scores = cosmos_db.get_container_client("appvitals-scores")
reports = cosmos_db.get_container_client("appvitals-reports")
state = cosmos_db.get_container_client("appvitals-state")
feedback = cosmos_db.get_container_client("appvitals-feedback")

PARTITION_KEYS = {
    "snapshots": "app_id",
    "scores": "app_id",
    "reports": "period",
    "state": "scope",
    "feedback": "user_id",
}

# The queries are constants, because simulated/memory.py recognizes them
LATEST_SNAPSHOT = (
    "SELECT TOP 1 * FROM c WHERE c.source = @source AND c.status = 'used' AND c.used_from <= @moment "
    "ORDER BY c.used_from DESC"
)
WAITING = "SELECT * FROM c WHERE c.collection = @collection AND c.status = 'waiting'"
FIND_RECORD = (
    "SELECT TOP 1 * FROM c WHERE c.source = @source AND c.status = 'used' "
    'AND ARRAY_CONTAINS(c.records, {"id": @record}, true) ORDER BY c.used_from DESC'
)
LATEST_RESULT = "SELECT TOP 1 * FROM c WHERE c.id <= @day ORDER BY c.id DESC"
RESULTS_BETWEEN = "SELECT * FROM c WHERE c.id >= @first AND c.id <= @last"
ALL_ITEMS = "SELECT * FROM c"

OWNER = secrets.token_hex(8)  # new for each start of the program
lock_until: datetime | None = None  # until when we hold the lock


class NoLock(Exception):
    """Another program holds the lock, or ours has expired."""


def now() -> datetime:
    """The current time in UTC."""
    return datetime.now(UTC)


async def read_or_none(container, item_id: str, partition_key: str) -> dict | None:
    """An item, or None if it doesn't exist."""
    try:
        return await container.read_item(item_id, partition_key=partition_key)
    except CosmosResourceNotFoundError:
        return None


async def run_query(container, query: str, parameters: dict, partition_key: str | None = None) -> list[dict]:
    """The items that a query finds, in one partition or in all."""
    options = {"partition_key": partition_key} if partition_key else {}
    named = [{"name": f"@{name}", "value": value} for name, value in parameters.items()]
    return [item async for item in container.query_items(query, parameters=named, **options)]


def ttl_until(moment: datetime) -> int | None:
    """The seconds until an item expires. None if that is over: then it must not be saved."""
    seconds = int((moment - now()).total_seconds())
    return seconds if seconds > 0 else None


def months_later(moment: datetime, months: int) -> datetime:
    """The same day some months later, or the last day of that month if it is shorter."""
    years, month = divmod(moment.month - 1 + months, 12)
    year = moment.year + years
    day = min(moment.day, calendar.monthrange(year, month + 1)[1])
    return moment.replace(year=year, month=month + 1, day=day)


async def save_until(container, item: dict, moment: datetime) -> None:
    """Save an item that expires at this moment. Cosmos DB counts from the last change, so each save sets the rest."""
    ttl = ttl_until(moment)
    if ttl is not None:
        await container.upsert_item({**item, "ttl": ttl})


# --- the lock ---


async def take_lock() -> bool:
    """Take the lock, or keep it for another LOCK_MINUTES. False if another program holds it."""
    global lock_until
    old = await read_or_none(state, "lock", "lock")
    if old and old["owner"] != OWNER and datetime.fromisoformat(old["expires_at"]) > now():
        lock_until = None
        return False

    expires_at = now() + timedelta(minutes=LOCK_MINUTES)
    lock = {"id": "lock", "scope": "lock", "owner": OWNER, "expires_at": expires_at.isoformat()}
    try:
        if old:
            await state.replace_item("lock", lock, etag=old["_etag"], match_condition=MatchConditions.IfNotModified)
        else:
            await state.create_item(lock)
    except (CosmosResourceExistsError, CosmosAccessConditionFailedError, CosmosResourceNotFoundError):
        lock_until = None
        return False  # another program was faster
    lock_until = expires_at
    return True


def has_lock() -> bool:
    """Whether we hold the lock. After the computer has slept, it has usually expired."""
    return lock_until is not None and now() < lock_until


def require_lock() -> None:
    """Called right before saving, so that we never overwrite the work of another program."""
    if not has_lock():
        raise NoLock


async def release_lock() -> None:
    """Delete the lock if it is ours, so that the next program needn't wait."""
    global lock_until
    lock_until = None
    lock = await read_or_none(state, "lock", "lock")
    if not lock or lock["owner"] != OWNER:
        return
    try:
        await state.delete_item(
            "lock", partition_key="lock", etag=lock["_etag"], match_condition=MatchConditions.IfNotModified
        )
    except (CosmosAccessConditionFailedError, CosmosResourceNotFoundError):
        pass  # it expired, and another program has taken it


# --- the made-up data ---


async def read_first_day() -> str | None:
    """The date of day 1 of the made-up data, or None if nothing was loaded yet."""
    item = await read_or_none(state, "start", "samples")
    return item["first_day"] if item else None


async def is_unfinished() -> bool:
    """Whether loading the made-up data has stopped halfway."""
    item = await read_or_none(state, "start", "samples")
    return item is not None and item["unfinished"]


async def save_start(first_day: str, unfinished: bool) -> None:
    """Save the date of day 1, and whether loading is still running."""
    require_lock()
    await state.upsert_item({"id": "start", "scope": "samples", "first_day": first_day, "unfinished": unfinished})


async def is_empty() -> bool:
    """Whether there is nothing in our containers, apart from the lock."""
    for name in PARTITION_KEYS:
        items = await run_query(globals()[name], ALL_ITEMS, {})
        if any(item["id"] != "lock" for item in items):
            return False
    return True


async def delete_everything() -> int:
    """Empty our five containers, apart from the lock. Returns the number of deleted items."""
    deleted = 0
    for name, partition_field in PARTITION_KEYS.items():
        container = globals()[name]
        for item in await run_query(container, ALL_ITEMS, {}):
            if item["id"] != "lock":
                if deleted % 100 == 0 and not await take_lock():  # many items take longer than the lock lasts
                    raise NoLock
                require_lock()
                await container.delete_item(item["id"], partition_key=item[partition_field])
                deleted += 1
    return deleted


# --- the state of the sources. Saving needs the lock ---


async def read_source_state(source: str) -> dict:
    """What we know about a source. A new one starts empty."""
    saved = await read_or_none(state, source, "source")
    if saved:
        return saved
    return {
        "id": source,
        "scope": "source",
        "completed_at": None,  # start of the last completed collection, also if its data waited
        "forced": False,  # due at once, after a doubtful refresh
        "next_try_at": None,  # after three failed attempts
        "failure": None,
        "waiting": None,
        "rejected": False,  # stale until the next normal collection
        "apps": {},
        "errors": [],
        "missing": [],
        "incomplete": [],
    }


async def save_source_state(source_state: dict) -> None:
    """Save the state of a source."""
    require_lock()
    await state.upsert_item(source_state)


async def save_unknown(source: str, records: list[dict], collected_at: datetime) -> None:
    """The records that belong to no application. The list is shortened, the count isn't."""
    require_lock()
    item = {
        "id": source,
        "scope": "unknown",
        "count": len(records),
        "records": records[:MAX_UNKNOWN],
        "collected_at": collected_at.isoformat(),
    }
    await save_until(state, item, collected_at + timedelta(days=KEEP_UNKNOWN_DAYS))


async def save_run(run_id: str, kind: str, started_at: datetime, details: dict) -> None:
    """One line of the log."""
    require_lock()
    item = {"id": run_id, "scope": "run", "kind": kind, "started_at": started_at.isoformat(), **details}
    await save_until(state, item, started_at + timedelta(days=KEEP_RUN_DAYS))


# --- snapshots. Saving needs the lock ---


async def save_snapshot(snapshot: dict) -> None:
    """Save a snapshot until 90 days after it was collected."""
    require_lock()
    collected_at = datetime.fromisoformat(snapshot["collected_at"])
    await save_until(snapshots, snapshot, collected_at + timedelta(days=KEEP_SNAPSHOT_DAYS))


async def latest_snapshot(app_id: str, source: str, moment: datetime) -> dict | None:
    """The snapshot that was in use at this moment."""
    parameters = {"source": source, "moment": moment.isoformat()}
    found = await run_query(snapshots, LATEST_SNAPSHOT, parameters, partition_key=app_id)
    return found[0] if found else None


async def waiting_snapshots(collection: str) -> list[dict]:
    """The snapshots of a collection that still wait for a decision."""
    return await run_query(snapshots, WAITING, {"collection": collection})


# --- results. Saving needs the lock ---


async def latest_result(app_id: str, day: str) -> dict | None:
    """The result of this day, or of the latest day before it."""
    found = await run_query(scores, LATEST_RESULT, {"day": day}, partition_key=app_id)
    return found[0] if found else None


async def save_result(result: dict, now: datetime) -> None:
    """Save the result of a day. It replaces an earlier one of the same day."""
    require_lock()
    await save_until(scores, result, months_later(now, KEEP_RESULT_MONTHS))


async def results_between(app_id: str | None, first: str, last: str) -> list[dict]:
    """The results of one application from one day to another, oldest first. Without an application: of all."""
    found = await run_query(scores, RESULTS_BETWEEN, {"first": first, "last": last}, partition_key=app_id)
    return sorted(found, key=lambda result: result["id"])


# --- reports ---


async def list_reports() -> list[dict]:
    """All versions of all reports, newest period first."""
    found = await run_query(reports, ALL_ITEMS, {})
    return sorted(found, key=lambda report: (report["period"], report["id"]), reverse=True)


async def read_report(period: str, report_id: str) -> dict | None:
    """One version of a report."""
    return await read_or_none(reports, report_id, period)


async def create_report(report: dict) -> bool:
    """Save a new version. False if it exists already."""
    try:
        await reports.create_item(report)
    except CosmosResourceExistsError:
        return False
    return True


async def replace_report(report: dict, etag: str) -> bool:
    """Save a changed report. False if someone else has changed it since this etag was read."""
    try:
        await reports.replace_item(report["id"], report, etag=etag, match_condition=MatchConditions.IfNotModified)
    except (CosmosAccessConditionFailedError, CosmosResourceNotFoundError):
        return False
    return True


async def read_attempt(period: str, name: str) -> dict:
    """How often writing a report has failed, and when it may be tried again."""
    empty = {"attempts": 0, "next_try_at": None}
    return await read_or_none(state, f"{period}_{name}", "report_attempt") or empty


async def save_attempt(period: str, name: str, attempts: int, next_try_at: datetime) -> None:
    """Remember a failed attempt."""
    require_lock()
    item = {"id": f"{period}_{name}", "scope": "report_attempt", "attempts": attempts}
    item["next_try_at"] = next_try_at.isoformat()
    await save_until(state, item, next_try_at + timedelta(days=KEEP_RUN_DAYS))


# --- what the pages need ---


async def find_record(app_id: str, source: str, record_id: str) -> dict | None:
    """The latest used snapshot that contains this record."""
    parameters = {"source": source, "record": record_id}
    found = await run_query(snapshots, FIND_RECORD, parameters, partition_key=app_id)
    return found[0] if found else None


async def read_unknown(source: str) -> dict:
    """The records of a source that belong to no application."""
    return await read_or_none(state, source, "unknown") or {"count": 0, "records": []}


# --- feedback ---


def local_user_id() -> str:
    """The object ID of whoever ran `az login`."""
    token = credential.get_token("https://cosmos.azure.com/.default").token
    middle_part = token.split(".")[1]
    padding = "=" * (-len(middle_part) % 4)  # tokens leave it out, but Python needs it
    claims = json.loads(base64.urlsafe_b64decode(middle_part + padding))
    return claims["oid"]  # only read, not verified: we asked for the token ourselves


async def save_feedback(item: dict, moment: datetime) -> None:
    """Save stars or a reported score. This needs no lock."""
    item = {**item, "at": moment.isoformat()}
    await save_until(feedback, item, months_later(moment, KEEP_RESULT_MONTHS))


async def read_stars(user_id: str, period: str, report_id: str) -> int | None:
    """The stars that this user gave a report."""
    item = await read_or_none(feedback, f"stars_{period}_{report_id}", user_id)
    return item["stars"] if item else None
