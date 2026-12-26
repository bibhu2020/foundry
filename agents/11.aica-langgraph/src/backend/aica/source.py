"""Reads the bots' data and brings it into one shape. There is no function here that writes."""

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta

from azure.cosmos.exceptions import CosmosResourceNotFoundError

from aica.clients import cosmos_db
from aica.config import IDLE_MINUTES
from aica.models import Conversation, Message, ended_at

BOTS = ("ask-microsoft", "store-assistant")
SUBJECTS = {
    "ask-microsoft": "Azure and Microsoft's cloud products",
    "store-assistant": "products, orders and returns in the Microsoft Store",
}
# https://a.example/x?mail=dana#top -> https://a.example/x
ADDRESS_WITH_EXTRAS = re.compile(r"(https?://[^\s?#]+)[?#]\S*")

container = cosmos_db.get_container_client("aica-source")


class Unreadable(Exception):
    """A record lacks a field that we need, or the field makes no sense. Holds only the field's name."""

    def __init__(self, field: str):
        super().__init__(field)
        self.field = field


# --- reading ---


async def list_changed(bot: str, since: datetime) -> list[dict]:
    """The records of a bot that changed since this time."""
    items = container.query_items(
        "SELECT * FROM c WHERE c._ts >= @since",
        parameters=[{"name": "@since", "value": int(since.timestamp())}],
        partition_key=bot,
    )
    return [item async for item in items]


async def read(bot: str, conversation_id: str) -> dict | None:
    """One record, or None if it doesn't exist any more."""
    try:
        return await container.read_item(conversation_id, partition_key=bot)
    except CosmosResourceNotFoundError:
        return None


async def list_ids(bot: str) -> set[str]:
    """The IDs of all conversations that the source has of this bot."""
    items = container.query_items("SELECT VALUE c.id FROM c", partition_key=bot)
    return {item async for item in items}


# --- one shape for all bots ---


def remove_extras(text: str) -> str:
    """Page addresses without what follows ? or #, because personal data can hide there."""
    return ADDRESS_WITH_EXTRAS.sub(r"\1", text)


def read_field(record: dict, field: str, kind: type):
    """A required field. Raises Unreadable if it is missing or has another type."""
    value = record.get(field)
    if not isinstance(value, kind):
        raise Unreadable(field)
    return value


def read_iso_time(record: dict, field: str) -> datetime:
    """A required time such as 2026-12-14T10:15:00+00:00. It must have a time zone."""
    try:
        time = datetime.fromisoformat(read_field(record, field, str))
    except ValueError as error:
        raise Unreadable(field) from error
    if time.tzinfo is None:
        raise Unreadable(field)
    return time.astimezone(UTC)


def read_millisecond_time(record: dict, field: str) -> datetime:
    """A required time in milliseconds since 1970, such as 1797505723000."""
    milliseconds = read_field(record, field, int)
    try:
        return datetime.fromtimestamp(milliseconds / 1000, UTC)
    except (ValueError, OverflowError, OSError) as error:  # far outside of any calendar
        raise Unreadable(field) from error


def from_ask_microsoft(bot: str, raw: dict) -> Conversation:
    """The format of Ask Microsoft."""
    roles = {"user": "customer", "assistant": "bot"}
    messages = []
    for number, item in enumerate(read_field(raw, "messages", list), start=1):
        role = read_field(item, "role", str)
        if role not in roles:
            raise Unreadable("role")
        message = Message(
            number=number,
            role=roles[role],
            text=remove_extras(read_field(item, "text", str)),
            sent_at=read_iso_time(item, "ts"),
            cited_pages=[remove_extras(page) for page in item.get("citations") or []],
        )
        messages.append(message)
    if not messages:
        raise Unreadable("messages")
    return Conversation(
        bot=bot,
        id=raw["id"],
        ended=raw.get("status") == "ended",
        may_contact=raw.get("consentToContact") is True,
        messages=messages,
    )


def from_store_assistant(bot: str, raw: dict) -> Conversation:
    """The format of Store Assistant."""
    roles = {"customer": "customer", "bot": "bot"}
    messages = []
    for number, item in enumerate(read_field(raw, "turns", list), start=1):
        role = read_field(item, "from", str)
        if role not in roles:
            raise Unreadable("from")
        message = Message(
            number=number,
            role=roles[role],
            text=remove_extras(read_field(item, "body", str)),
            sent_at=read_millisecond_time(item, "at"),
            cited_pages=[remove_extras(page) for page in item.get("links") or []],
        )
        messages.append(message)
    if not messages:
        raise Unreadable("turns")
    return Conversation(
        bot=bot,
        id=raw["id"],
        ended=raw.get("state") == "closed",
        may_contact=raw.get("marketingConsent") == "granted",
        messages=messages,
    )


def to_conversation(bot: str, raw: dict) -> Conversation:
    """A bot's record in our own shape."""
    if bot in ("ask-microsoft", "test-bot"):  # evals/collecting.py uses the same format
        return from_ask_microsoft(bot, raw)
    if bot == "store-assistant":
        return from_store_assistant(bot, raw)
    raise ValueError(f"Unknown bot {bot}")


def content_hash(conversation: Conversation) -> str:
    """Changes only if something changes that matters for the analysis."""
    messages = []
    for message in conversation.messages:
        messages.append([message.number, message.role, message.text, message.sent_at.isoformat(), message.cited_pages])
    content = json.dumps([conversation.may_contact, messages])
    return hashlib.sha256(content.encode()).hexdigest()


def is_finished(conversation: Conversation, now: datetime) -> bool:
    """Ended by the bot, or nobody has written for a while."""
    return conversation.ended or ended_at(conversation) <= now - timedelta(minutes=IDLE_MINUTES)
