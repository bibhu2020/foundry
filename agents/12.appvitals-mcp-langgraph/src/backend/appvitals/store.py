"""Everything that reads or writes the database, and the lock."""

import secrets
from datetime import UTC, datetime, timedelta

from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from appvitals.clients import cosmos_db
from appvitals.config import LOCK_MINUTES

snapshots = cosmos_db.get_container_client("appvitals-snapshots")
scores = cosmos_db.get_container_client("appvitals-scores")
reports = cosmos_db.get_container_client("appvitals-reports")
state = cosmos_db.get_container_client("appvitals-state")
feedback = cosmos_db.get_container_client("appvitals-feedback")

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
