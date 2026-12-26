"""Everything that reads or writes Cosmos DB."""

import base64
import json
from datetime import UTC, datetime, timedelta
from functools import cache

from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosBatchOperationError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from srebuddy.clients import cosmos_db, credential
from srebuddy.config import INDEX_NAME, LOCK_MINUTES
from srebuddy.models import Turn

ingestion = cosmos_db.get_container_client("srebuddy-ingestion")
conversations = cosmos_db.get_container_client("srebuddy-conversations")
ratings = cosmos_db.get_container_client("srebuddy-ratings")

SAVE_ATTEMPTS = 3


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


# --- ingestion: image descriptions ---


async def read_image(image_hash: str) -> str:
    """The saved description of an image, or "" if there is none."""
    try:
        item = await ingestion.read_item(f"image-{image_hash}", partition_key="image")
    except CosmosResourceNotFoundError:
        return ""
    return item["description"]


async def save_image(image_hash: str, description: str) -> None:
    """Remember the description of an image, so that it is paid for only once."""
    await ingestion.upsert_item({"id": f"image-{image_hash}", "source_type": "image", "description": description})


# --- conversations ---


async def load_conversation(user_id: str, conversation_id: str) -> tuple[dict | None, list[Turn]]:
    """The conversation, or None if it is new, and its turns from the oldest to the newest."""
    # One query for everything, so that compression can't change the conversation between two reads
    items = conversations.query_items("SELECT * FROM c", partition_key=[user_id, conversation_id])
    conversation = None
    turns = []
    async for item in items:
        if item["type"] == "conversation":
            conversation = item
        else:
            turns.append(item)
    turns.sort(key=lambda turn: turn["number"])
    return conversation, turns


async def read_conversation(user_id: str, conversation_id: str) -> dict | None:
    """The conversation without its turns, or None if it is new."""
    try:
        return await conversations.read_item("conversation", partition_key=[user_id, conversation_id])
    except CosmosResourceNotFoundError:
        return None


def make_conversation(user_id: str, conversation_id: str, first_question: str) -> dict:
    """A new conversation without turns."""
    return {
        "id": "conversation",
        "type": "conversation",
        "user_id": user_id,
        "conversation_id": conversation_id,
        "title": first_question[:80],
        "started_at": now().isoformat(),
        "last_used_at": now().isoformat(),
        "turn_count": 0,
        "counts": {},
        "summary": "",
    }


def count_turn(conversation: dict, turn: Turn) -> None:
    """Update the numbers that the conversation keeps about its turns."""
    conversation["turn_count"] += 1
    conversation["last_used_at"] = now().isoformat()
    by_version = conversation["counts"].setdefault(turn["outcome"], {})
    by_version[turn["code_version"]] = by_version.get(turn["code_version"], 0) + 1


async def save_turn(user_id: str, conversation_id: str, turn: Turn) -> None:
    """Save a turn together with its conversation: both or neither."""
    for attempt in range(1, SAVE_ATTEMPTS + 1):
        conversation = await read_conversation(user_id, conversation_id)
        if conversation:
            options = {"if_match_etag": conversation["_etag"]}
            count_turn(conversation, turn)
            save_conversation = ("replace", ("conversation", conversation), options)
        else:
            conversation = make_conversation(user_id, conversation_id, turn["question"])
            count_turn(conversation, turn)
            save_conversation = ("create", (conversation,))

        item = {
            **turn,
            "user_id": user_id,
            "conversation_id": conversation_id,
            "number": conversation["turn_count"],
        }
        try:
            await conversations.execute_item_batch(
                [("create", (item,)), save_conversation], partition_key=[user_id, conversation_id]
            )
            return
        except CosmosBatchOperationError as error:
            another_tab_was_faster = error.status_code in (409, 412)
            if not another_tab_was_faster or attempt == SAVE_ATTEMPTS:
                raise


async def save_summary(user_id: str, conversation: dict, summary: str, covered_turn_ids: list[str]) -> bool:
    """Save the summary and delete the turns it covers: both or neither. False if the conversation has changed."""
    updated = {**conversation, "summary": summary}
    operations = [("replace", ("conversation", updated), {"if_match_etag": conversation["_etag"]})]
    for turn_id in covered_turn_ids:
        operations.append(("delete", (turn_id,)))
    try:
        await conversations.execute_item_batch(operations, partition_key=[user_id, conversation["conversation_id"]])
    except CosmosBatchOperationError as error:
        if error.status_code in (404, 412):
            return False
        raise
    return True


async def list_conversations(user_id: str) -> list[dict]:
    """The 100 conversations that this user used last, newest first."""
    items = conversations.query_items(
        "SELECT c.conversation_id, c.title, c.last_used_at FROM c WHERE c.type = 'conversation'",
        partition_key=[user_id],  # the first part of the key only: all items of this user
    )
    found = [item async for item in items]
    found.sort(key=lambda item: item["last_used_at"], reverse=True)
    return found[:100]


# --- ratings ---


async def read_turn(user_id: str, answer_id: str) -> Turn | None:
    """One turn of this user, whatever conversation it is in."""
    items = conversations.query_items(
        "SELECT * FROM c WHERE c.type = 'turn' AND c.id = @id",
        parameters=[{"name": "@id", "value": answer_id}],
        partition_key=[user_id],
    )
    async for item in items:
        return item
    return None


async def save_rating(user_id: str, answer_id: str, stars: int) -> bool:
    """Save or replace the rating of an answer. False if the answer can't be rated."""
    try:
        rating = await ratings.read_item(answer_id, partition_key=user_id)
    except CosmosResourceNotFoundError:
        turn = await read_turn(user_id, answer_id)
        if not turn or turn["outcome"] == "needs_details":
            return False
        # A copy, because the turn is deleted when the conversation is compressed
        rating = {"id": answer_id, "user_id": user_id}
        for name in ("conversation_id", "question", "answer", "outcome", "sources", "code_version"):
            rating[name] = turn[name]
    rating["stars"] = stars
    rating["rated_at"] = now().isoformat()
    await ratings.upsert_item(rating)
    return True


async def read_ratings(user_id: str, answer_ids: list[str]) -> dict[str, int]:
    """The stars that this user gave to these answers. Answers without a rating are left out."""
    items = ratings.query_items(
        "SELECT c.id, c.stars FROM c WHERE ARRAY_CONTAINS(@ids, c.id)",
        parameters=[{"name": "@ids", "value": answer_ids}],
        partition_key=user_id,
    )
    return {item["id"]: item["stars"] async for item in items}


# --- for the ratings report: all users ---


async def list_all_counts() -> list[dict]:
    """The number of answers in each conversation, by outcome and code version."""
    items = conversations.query_items("SELECT VALUE c.counts FROM c WHERE c.type = 'conversation'")
    return [item async for item in items]


async def list_all_ratings() -> list[dict]:
    """Every rating that hasn't expired."""
    return [item async for item in ratings.query_items("SELECT * FROM c")]


# --- user ---


@cache
def local_user_id() -> str:
    """The object ID of whoever ran `az login`."""
    token = credential.get_token("https://cosmos.azure.com/.default").token
    middle_part = token.split(".")[1]
    padding = "=" * (-len(middle_part) % 4)  # tokens leave it out, but Python needs it
    claims = json.loads(base64.urlsafe_b64decode(middle_part + padding))
    return claims["oid"]  # only read, not verified: we asked for the token ourselves
