"""Everything that reads or writes our own containers in Cosmos DB."""

import base64
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from functools import cache

from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosBatchOperationError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from aica.clients import cosmos_db, credential
from aica.config import KEEP_DAYS, KEEP_REPORT_DAYS, LOCK_MINUTES
from aica.figures import week_start
from aica.models import Message

conversations = cosmos_db.get_container_client("aica-conversations")
runs = cosmos_db.get_container_client("aica-runs")
reports = cosmos_db.get_container_client("aica-reports")
ratings = cosmos_db.get_container_client("aica-ratings")

SAVE_ATTEMPTS = 3


class RunActive(Exception):
    """Another run holds the lock."""


def now() -> datetime:
    """The current time in UTC."""
    return datetime.now(UTC)


def remaining_seconds(until: datetime) -> int:
    """For "ttl". Cosmos DB counts from the last change, so every save sets what is left until a fixed date."""
    return max(1, int((until - now()).total_seconds()))


def conversation_ttl(ended_at: str) -> int:
    """How long a conversation that ended at this time is still kept."""
    return remaining_seconds(datetime.fromisoformat(ended_at) + timedelta(days=KEEP_DAYS))


async def read_or_none(container, item_id: str, partition_key: str) -> dict | None:
    """An item, or None if it doesn't exist."""
    try:
        return await container.read_item(item_id, partition_key=partition_key)
    except CosmosResourceNotFoundError:
        return None


# --- conversations: reading ---


async def list_states(bot: str) -> dict[str, dict]:
    """What a run must know about each stored conversation of a bot, by key."""
    items = conversations.query_items(
        "SELECT c.conversation_key, c.conversation_id, c.status, c.reason, c.hash, c.attempts, c.may_contact, "
        "c.reviewed_by, c.ended_at FROM c WHERE c.id = 'record' AND c.bot = @bot",
        parameters=[{"name": "@bot", "value": bot}],
    )
    return {item["conversation_key"]: item async for item in items}


async def list_records(weeks: list[str], bots: tuple[str, ...]) -> list[dict]:
    """The records of these weeks, whatever their status."""
    items = conversations.query_items(
        "SELECT * FROM c WHERE c.id = 'record' AND ARRAY_CONTAINS(@bots, c.bot) AND ARRAY_CONTAINS(@weeks, c.week)",
        parameters=[{"name": "@bots", "value": list(bots)}, {"name": "@weeks", "value": weeks}],
    )
    return [item async for item in items]


async def list_by_status(statuses: list[str], bots: tuple[str, ...]) -> list[dict]:
    """The records with one of these statuses, oldest first."""
    items = conversations.query_items(
        "SELECT * FROM c WHERE c.id = 'record' AND ARRAY_CONTAINS(@bots, c.bot) "
        "AND ARRAY_CONTAINS(@statuses, c.status)",
        parameters=[{"name": "@bots", "value": list(bots)}, {"name": "@statuses", "value": statuses}],
    )
    return sorted([item async for item in items], key=lambda item: item["ended_at"])


async def list_leads(bots: tuple[str, ...]) -> list[dict]:
    """The records with a lead score, whose customers may be contacted."""
    items = conversations.query_items(
        "SELECT * FROM c WHERE c.id = 'record' AND ARRAY_CONTAINS(@bots, c.bot) AND c.status = 'counted' "
        "AND c.may_contact = true AND IS_NUMBER(c.labels.buying.score)",
        parameters=[{"name": "@bots", "value": list(bots)}],
    )
    return [item async for item in items]


async def list_weeks(bots: tuple[str, ...]) -> list[str]:
    """The weeks from which there are records, oldest first."""
    items = conversations.query_items(
        "SELECT c.week FROM c WHERE c.id = 'record' AND ARRAY_CONTAINS(@bots, c.bot)",
        parameters=[{"name": "@bots", "value": list(bots)}],
    )
    return sorted({item["week"] async for item in items})


async def read_record(key: str) -> dict | None:
    """The status and labels of a conversation."""
    return await read_or_none(conversations, "record", key)


async def read_transcript(key: str) -> dict | None:
    """The masked messages of a conversation."""
    return await read_or_none(conversations, "transcript", key)


# --- conversations: changing ---


def is_conflict(error: CosmosBatchOperationError) -> bool:
    """Whether someone else has changed the item since we read it."""
    return error.status_code in (409, 412)


def make_transcript(record: dict, messages: list[Message]) -> dict:
    """The masked messages as they are stored."""
    rows = [asdict(message) | {"sent_at": message.sent_at.isoformat()} for message in messages]
    return {
        "id": "transcript",
        "conversation_key": record["conversation_key"],
        "messages": rows,
        "ttl": record["ttl"],
    }


async def replace_record(old: dict, new: dict) -> None:
    """Replace the record, and delete the transcript if the new record has none. Both or neither."""
    operations = [("replace", ("record", new), {"if_match_etag": old["_etag"]})]
    if old["has_transcript"] and not new["has_transcript"]:
        operations.append(("delete", ("transcript",)))
    await conversations.execute_item_batch(operations, partition_key=old["conversation_key"])


async def save_conversation(record: dict, messages: list[Message] | None) -> None:
    """Save a result. Only the statuses "counted" and "review" have messages.

    A conversation that a person has removed meanwhile stays removed.
    """
    key = record["conversation_key"]
    record = record | {"id": "record", "has_transcript": bool(messages), "ttl": conversation_ttl(record["ended_at"])}
    for attempt in range(1, SAVE_ATTEMPTS + 1):
        old = await read_record(key)
        if old and old["status"] == "removed":
            await extend_removed(key, record["ended_at"])
            return

        if old:
            operations = [("replace", ("record", record), {"if_match_etag": old["_etag"]})]
        else:
            operations = [("create", (record,))]
        if messages:
            operations.append(("upsert", (make_transcript(record, messages),)))
        elif old and old["has_transcript"]:
            operations.append(("delete", ("transcript",)))
        try:
            await conversations.execute_item_batch(operations, partition_key=key)
            return
        except CosmosBatchOperationError as error:
            if not is_conflict(error) or attempt == SAVE_ATTEMPTS:
                raise


async def change_record(key: str, change) -> None:
    """Read the record, let `change` make the new version of it, and save that. Again if someone was faster."""
    for attempt in range(1, SAVE_ATTEMPTS + 1):
        old = await read_record(key)
        if not old:
            return
        new = change(old)
        new["ttl"] = conversation_ttl(new["ended_at"])
        try:
            await replace_record(old, new)
            return
        except CosmosBatchOperationError as error:
            if not is_conflict(error) or attempt == SAVE_ATTEMPTS:
                raise


async def extend_removed(key: str, ended_at: str) -> None:
    """The customer went on writing in a removed conversation: it stays removed, but for longer."""
    await change_record(key, lambda old: old | {"ended_at": ended_at})


async def forget_hash(key: str) -> None:
    """Let the next run analyze a conversation again, with all its attempts. The old result counts until then."""
    await change_record(key, lambda old: old | {"hash": "", "attempts": 0})


async def remove_conversation(key: str) -> None:
    """A person saw personal data: delete everything except the fact that it was removed."""
    await delete_ratings_for(key)
    await change_record(key, make_removed)


def make_removed(old: dict) -> dict:
    """The record of a removed conversation."""
    return old | {
        "status": "removed",
        "reason": now().date().isoformat(),
        "labels": None,
        "hash": "",
        "reviewed_by": None,
        "has_transcript": False,
    }


async def withdraw_consent(key: str) -> None:
    """Delete the company, the score and the text at once. The empty hash lets a run analyze it again."""
    await delete_ratings_for(key)
    await change_record(key, make_withdrawn)


def make_withdrawn(old: dict) -> dict:
    """The record without company and score."""
    new = old | {"may_contact": False, "hash": "", "has_transcript": False}
    labels = old["labels"]
    if labels and labels["buying"]:
        new["labels"] = labels | {"buying": labels["buying"] | {"company": None, "score": None}}
    return new


async def save_review(record: dict, labels: dict, user_id: str) -> bool:
    """Count a result that a person has confirmed. False if it has changed since `record` was read."""
    reviewed = record | {
        "labels": labels,
        "status": "counted",
        "reason": "",
        "reviewed_by": user_id,
        "reviewed_at": now().isoformat(),
        "ttl": conversation_ttl(record["ended_at"]),
    }
    try:
        await replace_record(record, reviewed)
        return True
    except CosmosBatchOperationError as error:
        if is_conflict(error) or error.status_code == 404:
            return False
        raise


async def delete_ratings_for(key: str) -> None:
    """Delete the ratings of all users that link to this conversation, because they hold a copy of the answer."""
    items = ratings.query_items(
        "SELECT c.id, c.user_id FROM c WHERE ARRAY_CONTAINS(c.conversation_keys, @key)",
        parameters=[{"name": "@key", "value": key}],
    )
    found = [item async for item in items]
    for item in found:
        await ratings.delete_item(item["id"], partition_key=item["user_id"])


async def delete_conversation(key: str) -> None:
    """Delete everything about a conversation."""
    await delete_ratings_for(key)
    record = await read_record(key)
    if not record:
        return
    operations = [("delete", ("record",))]
    if record["has_transcript"]:
        operations.append(("delete", ("transcript",)))
    await conversations.execute_item_batch(operations, partition_key=key)


# --- runs: the lock ---


def make_lock(scope: str, run_id: str, cost: float) -> dict:
    """A lock that expires in LOCK_MINUTES, so that a crashed run doesn't block the next one forever."""
    expires_at = now() + timedelta(minutes=LOCK_MINUTES)
    return {"id": "lock", "scope": scope, "run_id": run_id, "expires_at": expires_at.isoformat(), "cost": cost}


async def replace_lock(old_lock: dict, new_lock: dict) -> None:
    """Replace the lock. Raises RunActive if someone else changed it since we read it."""
    try:
        await runs.replace_item("lock", new_lock, etag=old_lock["_etag"], match_condition=MatchConditions.IfNotModified)
    except (CosmosAccessConditionFailedError, CosmosResourceNotFoundError) as error:
        raise RunActive from error


async def take_lock(scope: str, run_id: str) -> float:
    """Make this the only active run. Raises RunActive if there is another one.

    Returns what a crashed run has spent, so that a crash can't reset the cost limit.
    """
    try:
        await runs.create_item(make_lock(scope, run_id, 0.0))
        return 0.0
    except CosmosResourceExistsError as error:
        old_lock = await read_or_none(runs, "lock", scope)
        if not old_lock or datetime.fromisoformat(old_lock["expires_at"]) > now():
            raise RunActive from error
        await replace_lock(old_lock, make_lock(scope, run_id, old_lock["cost"]))
        return old_lock["cost"]


async def renew_lock(scope: str, run_id: str, cost: float) -> None:
    """Keep the lock for another LOCK_MINUTES. Raises RunActive if it is no longer ours."""
    old_lock = await read_or_none(runs, "lock", scope)
    if not old_lock or old_lock["run_id"] != run_id:
        raise RunActive
    await replace_lock(old_lock, make_lock(scope, run_id, cost))


async def release_lock(scope: str, run_id: str) -> None:
    """Delete the lock, but only if it is ours."""
    lock = await read_or_none(runs, "lock", scope)
    if not lock or lock["run_id"] != run_id:
        return
    try:
        await runs.delete_item(
            "lock", partition_key=scope, etag=lock["_etag"], match_condition=MatchConditions.IfNotModified
        )
    except (CosmosResourceNotFoundError, CosmosAccessConditionFailedError):
        return  # it expired, and someone else has taken it


# --- runs: what the next run must know ---


async def read_checkpoint(scope: str, bot: str) -> dict | None:
    """Where the last complete run of a bot started, or None before the first run."""
    return await read_or_none(runs, f"checkpoint-{bot}", scope)


async def save_checkpoint(scope: str, bot: str, value: str | None, start: str, compared_on: str | None) -> None:
    """`value` is None until a run is complete, `start` the oldest end date, `compared_on` the last look for deletions."""
    item = {
        "id": f"checkpoint-{bot}",
        "scope": scope,
        "value": value,
        "start": start,
        "compared_on": compared_on,
    }
    await runs.upsert_item(item)


async def read_pause(scope: str) -> dict | None:
    """The pause at the cost limit, or None."""
    return await read_or_none(runs, "pause", scope)


async def save_pause(scope: str, cost: float) -> None:
    """Analyze nothing until a person continues."""
    await runs.upsert_item({"id": "pause", "scope": scope, "since": now().isoformat(), "cost": cost})


async def delete_pause(scope: str) -> None:
    """End the pause, if there is one."""
    if await read_pause(scope):
        await runs.delete_item("pause", partition_key=scope)


async def read_deletion(scope: str, bot: str) -> dict | None:
    """Many conversations are missing at the source, and a person must confirm. None if not."""
    return await read_or_none(runs, f"deletion-{bot}", scope)


async def save_deletion(scope: str, bot: str, missing: int, stored: int, confirmed: bool) -> None:
    """Remember how many conversations are missing, and whether a person has confirmed it."""
    item = {
        "id": f"deletion-{bot}",
        "scope": scope,
        "missing": missing,
        "stored": stored,
        "found_at": now().isoformat(),
        "confirmed": confirmed,
    }
    await runs.upsert_item(item)


async def delete_deletion(scope: str, bot: str) -> None:
    """Nothing waits for a person any more."""
    if await read_deletion(scope, bot):
        await runs.delete_item(f"deletion-{bot}", partition_key=scope)


async def save_run(scope: str, run_id: str, started: datetime, counts: dict, cost: float, complete: bool) -> None:
    """The log of a run."""
    item = {
        "id": f"run-{run_id}",
        "scope": scope,
        "started_at": started.isoformat(),
        "finished_at": now().isoformat(),
        "counts": counts,
        "cost": cost,
        "complete": complete,
        "ttl": remaining_seconds(now() + timedelta(days=KEEP_DAYS)),
    }
    await runs.upsert_item(item)


async def last_run(scope: str) -> dict | None:
    """The log of the latest run, or None."""
    items = runs.query_items(
        "SELECT TOP 1 * FROM c WHERE IS_DEFINED(c.started_at) ORDER BY c.started_at DESC", partition_key=scope
    )
    async for item in items:
        return item
    return None


# --- reports ---


async def read_report(week: str) -> dict | None:
    """The saved report of a week."""
    return await read_or_none(reports, week, week[:4])


async def list_reports() -> list[dict]:
    """Week and creation time of each report, newest week first."""
    items = reports.query_items("SELECT c.id, c.created_at FROM c")
    return sorted([item async for item in items], key=lambda item: item["id"], reverse=True)


async def save_report(report: dict) -> None:
    """Save a report, and keep it until KEEP_REPORT_DAYS after its week ended."""
    week_end = datetime.combine(week_start(report["id"]) + timedelta(weeks=1), datetime.min.time(), UTC)
    expires = week_end + timedelta(days=KEEP_REPORT_DAYS)
    await reports.upsert_item(report | {"year": report["id"][:4], "ttl": remaining_seconds(expires)})


# --- ratings ---


def rating_id(kind: str, target: str) -> str:
    """One user has one rating per report or answer."""
    return f"{kind}-{target}"


async def save_rating(user_id: str, rating: dict) -> None:
    """Save a rating, or replace the one that this user gave before."""
    item = rating | {
        "id": rating_id(rating["kind"], rating["target"]),
        "user_id": user_id,
        "rated_at": now().isoformat(),
        "ttl": remaining_seconds(now() + timedelta(days=KEEP_DAYS)),
    }
    await ratings.upsert_item(item)


async def read_stars(user_id: str, kind: str, target: str) -> int | None:
    """The stars that this user gave, or None."""
    rating = await read_or_none(ratings, rating_id(kind, target), user_id)
    return rating["stars"] if rating else None


async def list_low_ratings(most_stars: int) -> list[dict]:
    """The ratings of all users with at most this many stars, newest first."""
    items = ratings.query_items(
        "SELECT * FROM c WHERE c.stars <= @most_stars", parameters=[{"name": "@most_stars", "value": most_stars}]
    )
    return sorted([item async for item in items], key=lambda item: item["rated_at"], reverse=True)


# --- the user ---


@cache
def local_user_id() -> str:
    """The object ID of whoever ran `az login`."""
    token = credential.get_token("https://cosmos.azure.com/.default").token
    middle_part = token.split(".")[1]
    padding = "=" * (-len(middle_part) % 4)  # tokens leave it out, but Python needs it
    claims = json.loads(base64.urlsafe_b64decode(middle_part + padding))
    return claims["oid"]  # only read, not verified: we asked for the token ourselves
