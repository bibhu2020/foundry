"""Everything that reads or writes Cosmos DB."""

import base64
import json
from datetime import UTC, datetime, timedelta
from functools import cache

from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from srebuddy.clients import cosmos_db, credential
from srebuddy.config import INDEX_NAME, LOCK_MINUTES

ingestion = cosmos_db.get_container_client("srebuddy-ingestion")


class RunActive(Exception):
    """Another ingestion run holds the lock of this source."""


def now() -> datetime:
    """The current time in UTC."""
    return datetime.now(UTC)


# --- ingestion: the lock ---


def make_lock(source_type: str, run_id: str) -> dict:
    """A lock that expires in LOCK_MINUTES, so that a crashed run doesn't block the source forever."""
    expires_at = now() + timedelta(minutes=LOCK_MINUTES)
    return {"id": "lock", "source_type": source_type, "run_id": run_id, "expires_at": expires_at.isoformat()}


async def replace_lock(old_lock: dict, new_lock: dict) -> None:
    """Replace the lock. Raises RunActive if someone else changed it since we read it."""
    try:
        await ingestion.replace_item(
            "lock", new_lock, etag=old_lock["_etag"], match_condition=MatchConditions.IfNotModified
        )
    except (CosmosAccessConditionFailedError, CosmosResourceNotFoundError) as error:
        raise RunActive from error


async def take_lock(source_type: str, run_id: str) -> None:
    """Make this the only active run of the source. Raises RunActive if there is another one."""
    new_lock = make_lock(source_type, run_id)
    try:
        await ingestion.create_item(new_lock)
    except CosmosResourceExistsError as error:
        old_lock = await ingestion.read_item("lock", partition_key=source_type)
        if datetime.fromisoformat(old_lock["expires_at"]) > now():
            raise RunActive from error
        await replace_lock(old_lock, new_lock)


async def renew_lock(source_type: str, run_id: str) -> None:
    """Keep the lock for another LOCK_MINUTES. Raises RunActive if it is no longer ours."""
    try:
        old_lock = await ingestion.read_item("lock", partition_key=source_type)
    except CosmosResourceNotFoundError as error:
        raise RunActive from error
    if old_lock["run_id"] != run_id:
        raise RunActive
    await replace_lock(old_lock, make_lock(source_type, run_id))


async def release_lock(source_type: str, run_id: str) -> None:
    """Delete the lock, but only if it is ours."""
    try:
        lock = await ingestion.read_item("lock", partition_key=source_type)
        if lock["run_id"] != run_id:
            return
        await ingestion.delete_item(
            "lock", partition_key=source_type, etag=lock["_etag"], match_condition=MatchConditions.IfNotModified
        )
    except (CosmosResourceNotFoundError, CosmosAccessConditionFailedError):
        return  # it expired, and someone else has taken it


# --- ingestion: documents and checkpoint ---


async def list_documents(source_type: str) -> dict[str, dict]:
    """The state of each document of a source, by path."""
    items = ingestion.query_items(
        "SELECT * FROM c WHERE STARTSWITH(c.id, 'doc-') AND c.index_name = @index_name",
        parameters=[{"name": "@index_name", "value": INDEX_NAME}],
        partition_key=source_type,
    )
    return {item["path"]: item async for item in items}


async def save_document(item: dict) -> None:
    """Create or replace the state of one document."""
    await ingestion.upsert_item(item)


async def delete_document(source_type: str, document_id: str) -> None:
    """Delete the state of one document."""
    await ingestion.delete_item(f"doc-{document_id}", partition_key=source_type)


async def read_checkpoint(source_type: str) -> dict | None:
    """Where the last complete run of a source ended, or None before the first one."""
    try:
        return await ingestion.read_item("checkpoint", partition_key=source_type)
    except CosmosResourceNotFoundError:
        return None


async def save_checkpoint(source_type: str, value: str) -> None:
    """Remember that a run is complete, and where the next one starts."""
    checkpoint = {
        "id": "checkpoint",
        "source_type": source_type,
        "value": value,
        "finished_at": now().isoformat(),
    }
    await ingestion.upsert_item(checkpoint)


# --- user ---


@cache
def local_user_id() -> str:
    """The object ID of whoever ran `az login`."""
    token = credential.get_token("https://cosmos.azure.com/.default").token
    middle_part = token.split(".")[1]
    padding = "=" * (-len(middle_part) % 4)  # tokens leave it out, but Python needs it
    claims = json.loads(base64.urlsafe_b64decode(middle_part + padding))
    return claims["oid"]  # only read, not verified: we asked for the token ourselves
