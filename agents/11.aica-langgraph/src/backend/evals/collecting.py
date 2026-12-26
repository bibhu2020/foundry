"""Collecting check: whole runs against the real database, with a made-up bot.

Masking and analysis are replaced by fixed results, so it costs nothing. The bot "test-bot" and the scope "test"
keep it apart from real data. Besides samples/load.py, this is the only file that writes to aica-source.

python -m evals.collecting
"""

import asyncio
import sys
from datetime import timedelta

from aica import analysis, collect, masking, source, store
from aica.clients import UnusableAnswer, Usage, close_all
from aica.models import make_key

BOT = "test-bot"
SCOPE = "test"
USER = "test-user"

results = []  # (name of the check, passed)
changed_sources = []  # stays empty if no run changes the source


def check(name: str, passed: bool) -> None:
    """Print and remember the result of one check."""
    results.append((name, passed))
    print(f"{'ok    ' if passed else 'FAILED'} {name}")


# --- fixed results ---


async def fixed_mask(conversation) -> masking.Masked:
    """Masks nothing: the texts contain no personal data."""
    return masking.Masked(conversation.messages, [], Usage(language_records=1))


async def fixed_analyze(conversation, masked) -> analysis.Result:
    """The first word of the conversation decides."""
    word = conversation.messages[0].text.split()[0]
    if word == "failing":
        raise UnusableAnswer(Usage())
    labels = {"buying": {"company": "Fabrikam", "score": 20, "signals": ["asks_price"]}}
    if word == "uncertain":
        return analysis.Result("review", "low_confidence", labels, Usage())
    return analysis.Result("counted", "", labels, Usage())


# --- the source ---


async def write(name: str, text: str = "hello", minutes_ago: int = 60, status: str = "ended", **fields) -> None:
    """Save a conversation at the source, as the bot would."""
    sent_at = store.now() - timedelta(minutes=minutes_ago)
    raw = {
        "id": name,
        "bot": BOT,
        "status": status,
        "consentToContact": True,
        "messages": [{"role": "user", "ts": sent_at.isoformat(), "text": text, "citations": []}],
    }
    await source.container.upsert_item(raw | fields)


async def read_source() -> dict[str, str]:
    """The version of each record at the source."""
    items = source.container.query_items("SELECT c.id, c._etag FROM c", partition_key=BOT)
    return {item["id"]: item["_etag"] async for item in items}


async def run() -> None:
    """One run. It must not change the source."""
    before = await read_source()
    await collect.run(scope=SCOPE, bots=(BOT,))
    if await read_source() != before:
        changed_sources.append(before)


# --- our containers ---


async def record_of(name: str) -> dict | None:
    """The stored record of a conversation."""
    return await store.read_record(make_key(BOT, name))


async def status_of(name: str) -> str:
    """Status and reason of a conversation, or "" if there is no record."""
    record = await record_of(name)
    if not record:
        return ""
    return f"{record['status']} {record['reason']}".strip()


async def has_text(name: str) -> bool:
    """Whether the masked messages are stored."""
    return await store.read_transcript(make_key(BOT, name)) is not None


async def rate(name: str) -> None:
    """A user rates an answer that links to this conversation."""
    rating = {"id": f"answer-{name}", "user_id": USER, "conversation_keys": [make_key(BOT, name)], "ttl": 3600}
    await store.ratings.upsert_item(rating)


async def is_rated(name: str) -> bool:
    """Whether that rating still exists."""
    return await store.read_or_none(store.ratings, f"answer-{name}", USER) is not None


async def compare_again() -> None:
    """Let the next run look for deletions, as on a new day."""
    checkpoint = await store.read_checkpoint(SCOPE, BOT)
    await store.save_checkpoint(SCOPE, BOT, checkpoint["value"], checkpoint["start"], None)


# --- the checks, one after the other ---


async def check_first_run() -> None:
    """All kinds of conversations at once."""
    await asyncio.gather(
        write("new"),
        write("open", minutes_ago=5, status="active"),
        write("idle", minutes_ago=31, status="active"),
        write("empty", text=" "),
        write("too-long", text="word " * 31_000),
        write("unreadable", messages=None),
        write("uncertain", text="uncertain question"),
        write("failing", text="failing question"),
        write("too-old", minutes_ago=91 * 24 * 60),
        *[write(f"filler-{number}") for number in range(4)],
    )
    await run()
    check("new: counted, with its text", await status_of("new") == "counted" and await has_text("new"))
    check("open: not collected yet", await status_of("open") == "")
    check("no message for 30 minutes: counted", await status_of("idle") == "counted")
    check("empty", await status_of("empty") == "empty")
    check("too long", await status_of("too-long") == "set_aside too_long")
    check("unreadable", await status_of("unreadable") == "set_aside unreadable:messages")
    check("uncertain: for review", await status_of("uncertain") == "review low_confidence")
    check(
        "failed, without text", await status_of("failing") == "failed UnusableAnswer" and not await has_text("failing")
    )
    check("older than 90 days: not collected", await status_of("too-old") == "")
    record = await record_of("new")
    days = record["ttl"] / (24 * 3600)
    check("expires 90 days after its end", 89.9 < days < 90)


async def check_repeated_run() -> None:
    """Running again changes only what must be tried again."""
    before = (await record_of("new"))["_etag"]
    await run()
    await run()
    check("repeated: not analyzed twice", (await record_of("new"))["_etag"] == before)
    check("failed three times: set aside", await status_of("failing") == "set_aside UnusableAnswer")


async def check_continued() -> None:
    """The customer goes on writing."""
    old_hash = (await record_of("new"))["hash"]
    await write("new", text="hello again", minutes_ago=1, status="active")
    await run()
    check("continued: the old result stays until the end", (await record_of("new"))["hash"] == old_hash)
    await write("new", text="failing now", minutes_ago=1)
    await run()
    check("continued and failed: no old result left", await status_of("new") == "failed UnusableAnswer")
    check("continued and failed: no old text left", not await has_text("new"))
    await write("new", text="hello once more", minutes_ago=1)
    await run()
    check("continued: new result", await status_of("new") == "counted" and await has_text("new"))


async def check_consent_and_pause() -> None:
    """Consent is withdrawn while AICA is paused."""
    await store.save_pause(SCOPE, 5.0)
    await rate("idle")
    await write("idle", minutes_ago=31, consentToContact=False)
    await write("while-paused")
    await run()
    buying = (await record_of("idle"))["labels"]["buying"]
    check("withdrawn: company and score deleted at once", buying["company"] is None and buying["score"] is None)
    check("withdrawn: text and rating deleted", not await has_text("idle") and not await is_rated("idle"))
    check("paused: nothing analyzed", await status_of("while-paused") == "")
    await store.delete_pause(SCOPE)
    await run()
    check("continued after the pause", await status_of("while-paused") == "counted" and await has_text("idle"))


async def check_cost_limit() -> None:
    """The limit is reached before the first conversation."""
    limit = collect.COST_LIMIT_USD
    collect.COST_LIMIT_USD = 0.0
    await write("over-the-limit")
    await run()
    collect.COST_LIMIT_USD = limit
    check("cost limit: paused", await store.read_pause(SCOPE) is not None and await status_of("over-the-limit") == "")
    await store.delete_pause(SCOPE)
    await run()
    check("cost limit: nothing is lost", await status_of("over-the-limit") == "counted")


async def check_removed() -> None:
    """A person removes a conversation, and the customer goes on writing."""
    await rate("filler-0")
    await store.remove_conversation(make_key(BOT, "filler-0"))
    await write("filler-0", text="hello again", minutes_ago=1)
    await run()
    record = await record_of("filler-0")
    check("removed: stays removed", record["status"] == "removed" and record["labels"] is None)
    check("removed: text and rating deleted", not await has_text("filler-0") and not await is_rated("filler-0"))


async def check_deletions() -> None:
    """Conversations disappear at the source."""
    await rate("filler-1")
    await source.container.delete_item("filler-1", partition_key=BOT)
    await compare_again()
    await run()
    check("deleted at the source: deleted here", await status_of("filler-1") == "" and not await has_text("filler-1"))
    check("deleted at the source: rating deleted", not await is_rated("filler-1"))

    for name in list(await read_source()):
        await source.container.delete_item(name, partition_key=BOT)
    await compare_again()
    await run()
    check("mass deletion: nothing deleted", await status_of("new") == "counted")
    check("mass deletion: waits for a person", await store.read_deletion(SCOPE, BOT) is not None)
    await collect.confirm_deletes(SCOPE, BOT)
    await run()
    check("mass deletion: done after the confirmation", await store.list_states(BOT) == {})


async def check_lock() -> None:
    """Two runs at once."""
    await store.take_lock(SCOPE, "other")
    try:
        await run()
        refused = False
    except store.RunActive:
        refused = True
    await store.release_lock(SCOPE, "other")
    check("second run at the same time: refused", refused)


# --- the whole check ---


async def clean_up() -> None:
    """Delete everything of the made-up bot."""
    places = [
        (source.container, "bot", f"c.bot = '{BOT}'"),
        (store.conversations, "conversation_key", f"STARTSWITH(c.conversation_key, '{BOT}_')"),
        (store.runs, "scope", f"c.scope = '{SCOPE}'"),
        (store.ratings, "user_id", f"c.user_id = '{USER}'"),
    ]
    for container, key_field, condition in places:
        items = [item async for item in container.query_items(f"SELECT c.id, c.{key_field} FROM c WHERE {condition}")]
        for item in items:
            await container.delete_item(item["id"], partition_key=item[key_field])


async def main() -> bool:
    """Run all checks. True if all of them passed."""
    masking.mask = fixed_mask
    analysis.analyze = fixed_analyze
    try:
        await clean_up()  # in case the last check was interrupted
        await check_first_run()
        await check_repeated_run()
        await check_continued()
        await check_consent_and_pause()
        await check_cost_limit()
        await check_removed()
        await check_lock()
        await check_deletions()
        check("no run has changed the source", not changed_sources)
    finally:
        await clean_up()
        await close_all()
    passed = sum(passed for _, passed in results)
    print(f"Collecting: {passed} of {len(results)} checks passed")
    return passed == len(results)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
