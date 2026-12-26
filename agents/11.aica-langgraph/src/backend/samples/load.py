"""Loads the sample conversations into aica-source, which stands in for the bots.

python -m samples.load --labeled-only   only the 120 with known labels
python -m samples.load                  all of them
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from aica.clients import close_all, cosmos_db

from samples.make import BOTS, FIRST_MONDAY, LABELS_FILE, WEEKS, read_lines, source_file

ALREADY_LOADED = (
    "Samples are already loaded. Use --replace to load them again. "
    "This also deletes AICA's results, reports and ratings."
)

# What --replace deletes: container, partition key field, condition.
# The scope "test" belongs to evals/collecting.py. Reports and ratings have no bot, and are about these two.
IS_SAMPLE_BOT = "c.bot IN ('ask-microsoft', 'store-assistant')"
# Transcripts have no field "bot", but every key starts with it
HAS_SAMPLE_KEY = (
    "STARTSWITH(c.conversation_key, 'ask-microsoft_') OR STARTSWITH(c.conversation_key, 'store-assistant_')"
)
TO_DELETE = [
    ("aica-source", "bot", IS_SAMPLE_BOT),
    ("aica-conversations", "conversation_key", HAS_SAMPLE_KEY),
    ("aica-runs", "scope", "c.scope != 'test'"),
    ("aica-reports", "year", "true"),
    ("aica-ratings", "user_id", "true"),
]


def weeks_to_shift(now: datetime) -> int:
    """How many weeks later the samples must be, so that their week 4 is the last complete week."""
    this_monday = (now - timedelta(days=now.weekday())).date()
    last_sample_monday = (FIRST_MONDAY + timedelta(weeks=WEEKS - 1)).date()
    return (this_monday - last_sample_monday).days // 7 - 1


def shift(raw: dict, weeks: int) -> dict:
    """The same record, with all its times moved by whole weeks."""
    moved = timedelta(weeks=weeks)
    if raw["bot"] == "ask-microsoft":
        messages = []
        for message in raw["messages"]:
            time = datetime.fromisoformat(message["ts"]) + moved
            messages.append(message | {"ts": time.isoformat()})
        return raw | {"messages": messages}
    turns = []
    for turn in raw["turns"]:
        turns.append(turn | {"at": turn["at"] + int(moved.total_seconds() * 1000)})
    return raw | {"turns": turns}


def read_samples(labeled_only: bool) -> list[dict]:
    """The sample records of both bots."""
    raws = [raw for bot in BOTS for raw in read_lines(source_file(bot))]
    if labeled_only:
        labeled = {label["id"] for label in read_lines(LABELS_FILE)}
        raws = [raw for raw in raws if raw["id"] in labeled]
    return raws


async def is_loaded() -> bool:
    """Whether the source holds conversations of the two bots."""
    query = f"SELECT TOP 1 c.id FROM c WHERE {IS_SAMPLE_BOT}"
    async for _ in cosmos_db.get_container_client("aica-source").query_items(query):
        return True
    return False


async def delete_all() -> None:
    """Delete the samples and everything AICA made from them."""
    for name, key_field, condition in TO_DELETE:
        container = cosmos_db.get_container_client(name)
        query = f"SELECT c.id, c.{key_field} FROM c WHERE {condition}"
        items = [item async for item in container.query_items(query)]
        for item in items:
            await container.delete_item(item["id"], partition_key=item[key_field])
        print(f"Deleted {len(items)} items from {name}")


async def load(labeled_only: bool, replace: bool) -> None:
    """Load the samples, unless they are there already."""
    if await is_loaded():
        if not replace:
            print(ALREADY_LOADED)
            return
        if input("Delete the samples and all of AICA's results, reports and ratings? [y/N] ") != "y":
            return
        await delete_all()
    raws = read_samples(labeled_only)
    weeks = weeks_to_shift(datetime.now(UTC))
    container = cosmos_db.get_container_client("aica-source")
    for raw in raws:
        await container.upsert_item(shift(raw, weeks))
    print(f"Loaded {len(raws)} conversations, moved by {weeks} weeks")


async def run(labeled_only: bool, replace: bool) -> None:
    """Load, and close the clients in any case."""
    try:
        await load(labeled_only, replace)
    finally:
        await close_all()


def main() -> None:
    """The command line."""
    parser = argparse.ArgumentParser(description="Load the sample conversations into aica-source")
    parser.add_argument("--labeled-only", action="store_true")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    asyncio.run(run(args.labeled_only, args.replace))


if __name__ == "__main__":
    main()
