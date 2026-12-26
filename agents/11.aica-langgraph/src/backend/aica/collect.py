"""Collects finished conversations, masks and analyzes them, and saves the results.

python -m aica.collect                                  one run
python -m aica.collect --watch                          a run every 15 minutes
python -m aica.collect --start 2026-11-01               first run only: the oldest end date
python -m aica.collect --continue                       go on after the pause at the cost limit
python -m aica.collect --confirm-deletes ask-microsoft  yes, these conversations were deleted
python -m aica.collect --retry <key>                    try a set-aside or held conversation again
python -m aica.collect --again                          analyze everything again that nobody has reviewed
"""

import argparse
import asyncio
import sys
import traceback
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import openai
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ServiceRequestError,
    ServiceResponseError,
)

from aica import analysis, masking, reports, source, store
from aica.clients import UnusableAnswer, Usage, add_usage, close_all, cost_of, is_refused
from aica.config import (
    CODE_VERSION,
    COST_LIMIT_USD,
    KEEP_DAYS,
    MAX_ATTEMPTS,
    MAX_CONVERSATION_TOKENS,
    MAX_DELETE_SHARE,
    OVERLAP_MINUTES,
    PARALLEL,
    RUN_EVERY_MINUTES,
    count_tokens,
)
from aica.figures import week_of
from aica.models import Conversation, Message, ended_at, make_key

RUN_ACTIVE = "Another run is active. Try again in a few minutes."
PAUSED = "Paused at the cost limit since {since}. Continue with: python -m aica.collect --continue"
SERVICE_DOWN = "An Azure service isn't reachable ({type}). Nothing is lost; the next run continues."
NOT_SIGNED_IN = "Run `az login`, then try again."
CHECK_DELETIONS = (
    "{missing} of {stored} conversations of {bot} are missing at the source. Nothing was deleted. "
    "If this is right: python -m aica.collect --confirm-deletes {bot}"
)


@dataclass
class Job:
    """A conversation that must be analyzed."""

    conversation: Conversation
    hash: str
    attempts: int  # how often this version has failed already


def make_record(conversation: Conversation, status: str, reason: str, content_hash: str, attempts: int) -> dict:
    """A record without labels. The store adds what it needs for saving."""
    end = ended_at(conversation)
    return {
        "conversation_key": make_key(conversation.bot, conversation.id),
        "bot": conversation.bot,
        "conversation_id": conversation.id,
        "status": status,
        "reason": reason,
        "hash": content_hash,
        "ended_at": end.isoformat(),
        "week": week_of(end),
        "may_contact": conversation.may_contact,
        "attempts": attempts,
        "labels": None,
        "reviewed_by": None,
        "reviewed_at": None,
        "code_version": CODE_VERSION,
        "analyzed_at": store.now().isoformat(),
    }


# --- deletions at the source ---


async def follow_deletions(scope: str, bot: str, states: dict[str, dict], checkpoint: dict) -> None:
    """Once a day, delete what the source no longer has. If a lot is missing, ask a person first."""
    today = store.now().date().isoformat()
    waiting = await store.read_deletion(scope, bot)
    confirmed = bool(waiting and waiting["confirmed"])
    if checkpoint["compared_on"] == today and not confirmed:
        return

    source_ids = await source.list_ids(bot)
    missing = [key for key, state in states.items() if state["conversation_id"] not in source_ids]
    if len(missing) > MAX_DELETE_SHARE * len(states) and not confirmed:
        await store.save_deletion(scope, bot, len(missing), len(states), confirmed=False)
        print(CHECK_DELETIONS.format(missing=len(missing), stored=len(states), bot=bot))
        return  # compared_on stays as it is, so that every run looks again

    for key in missing:
        await store.delete_conversation(key)
        del states[key]
    await store.delete_deletion(scope, bot)
    checkpoint["compared_on"] = today
    await store.save_checkpoint(scope, bot, checkpoint["value"], checkpoint["start"], today)


# --- choosing ---


def needs_retry(state: dict) -> bool:
    """Whether a run must look at a conversation although it hasn't changed at the source."""
    if state["status"] == "removed":
        return False
    if state["hash"] == "":  # consent withdrawn, --retry or --again
        return True
    failed = state["status"] == "failed" or (state["status"] == "held" and state["reason"] == "masking_error")
    return failed and state["attempts"] < MAX_ATTEMPTS


async def read_candidates(bot: str, states: dict[str, dict], checkpoint: dict) -> list[dict]:
    """The records that changed since the last complete run, and those that must be tried again."""
    since = datetime.fromtimestamp(0, UTC)
    if checkpoint["value"]:
        since = datetime.fromisoformat(checkpoint["value"]) - timedelta(minutes=OVERLAP_MINUTES)
    raws = await source.list_changed(bot, since)
    known = {raw["id"] for raw in raws}
    for state in states.values():
        if needs_retry(state) and state["conversation_id"] not in known:
            raw = await source.read(bot, state["conversation_id"])
            if raw:
                raws.append(raw)
    return raws


async def save_unreadable(bot: str, raw: dict, field: str) -> None:
    """Set a record aside that we can't read. We only know when it was changed."""
    changed_at = datetime.fromtimestamp(raw["_ts"], UTC)
    stand_in = Message(number=1, role="bot", text="", sent_at=changed_at, cited_pages=[])
    conversation = Conversation(bot=bot, id=raw["id"], ended=True, may_contact=False, messages=[stand_in])
    # The hash isn't empty, because an empty hash means "try again"
    record = make_record(conversation, "set_aside", f"unreadable:{field}", "unreadable", 0)
    await store.save_conversation(record, None)


async def select(bot: str, raws: list[dict], states: dict[str, dict], start: datetime, counts: Counter) -> list[Job]:
    """Choose what must be analyzed. Everything that needs no analysis is saved here."""
    jobs = []
    for raw in raws:
        try:
            conversation = source.to_conversation(bot, raw)
        except source.Unreadable as error:
            await save_unreadable(bot, raw, error.field)
            counts["set_aside"] += 1
            continue
        key = make_key(bot, conversation.id)
        state = states.get(key)
        content_hash = source.content_hash(conversation)
        end = ended_at(conversation)

        if state and state["status"] == "removed":
            if state["ended_at"] != end.isoformat():
                await store.extend_removed(key, end.isoformat())
            continue
        # Before the pause is checked, and even if the customer is still writing
        if state and state["may_contact"] and not conversation.may_contact:
            await store.withdraw_consent(key)
            state["hash"] = ""

        if not source.is_finished(conversation, store.now()):
            continue
        if end < start or end < store.now() - timedelta(days=KEEP_DAYS):
            continue
        if state and state["hash"] == content_hash and not needs_retry(state):
            continue

        if not any(message.role == "customer" and message.text.strip() for message in conversation.messages):
            await store.save_conversation(make_record(conversation, "empty", "", content_hash, 0), None)
            counts["empty"] += 1
            continue
        if sum(count_tokens(message.text) for message in conversation.messages) > MAX_CONVERSATION_TOKENS:
            await store.save_conversation(make_record(conversation, "set_aside", "too_long", content_hash, 0), None)
            counts["set_aside"] += 1
            continue

        same_version = state and state["hash"] == content_hash
        jobs.append(Job(conversation, content_hash, state["attempts"] if same_version else 0))
    return jobs


# --- processing ---


async def process(job: Job) -> tuple[str, Usage]:
    """Mask, analyze and save one conversation. Returns its status and what it cost."""
    conversation = job.conversation
    attempts = job.attempts + 1
    try:
        masked = await masking.mask(conversation)
    except masking.MaskingError as error:
        await store.save_conversation(make_record(conversation, "held", "masking_error", job.hash, attempts), None)
        return "held", error.usage

    try:
        result = await analysis.analyze(conversation, masked)
    except (UnusableAnswer, openai.BadRequestError) as error:
        if is_refused(error):
            status, reason = "set_aside", "content_filter"
        else:
            status = "set_aside" if attempts >= MAX_ATTEMPTS else "failed"
            reason = type(error).__name__
        await store.save_conversation(make_record(conversation, status, reason, job.hash, attempts), None)
        usage = error.usage if isinstance(error, UnusableAnswer) else Usage()  # a refused request costs nothing
        return status, add_usage(masked.usage, usage)

    record = make_record(conversation, result.status, result.reason, job.hash, 0)
    record["labels"] = result.labels
    messages = masked.messages if result.status in ("counted", "review") else None
    await store.save_conversation(record, messages)
    return result.status, add_usage(masked.usage, result.usage)


async def process_all(jobs: list[Job], scope: str, run_id: str, cost: float, counts: Counter) -> tuple[float, bool]:
    """Process PARALLEL conversations at a time. Returns the cost, and False if the cost limit stopped it."""
    for first in range(0, len(jobs), PARALLEL):
        if cost >= COST_LIMIT_USD:
            return cost, False
        batch = jobs[first : first + PARALLEL]
        results = await asyncio.gather(*[process(job) for job in batch], return_exceptions=True)
        errors = [result for result in results if isinstance(result, BaseException)]
        for result in results:
            if not isinstance(result, BaseException):
                status, usage = result
                counts[status] += 1
                cost += cost_of(usage)
        await store.renew_lock(scope, run_id, cost)
        if errors:
            raise errors[0]  # only outages and mistakes in our code get here
    return cost, True


# --- the run ---


async def run(scope: str = "real", bots: tuple[str, ...] = source.BOTS, start: datetime | None = None) -> None:
    """One run. `start` is used only if there is no checkpoint yet."""
    run_id = uuid.uuid4().hex
    started = store.now()
    first_start = start or started - timedelta(days=KEEP_DAYS)
    counts = Counter()
    cost = await store.take_lock(scope, run_id)
    try:
        jobs = []
        checkpoints = {}
        for bot in bots:
            # Before the source is read, so that new conversations never look deleted
            states = await store.list_states(bot)
            checkpoint = await store.read_checkpoint(scope, bot)
            if not checkpoint:
                checkpoint = {"value": None, "start": first_start.isoformat(), "compared_on": None}
            checkpoints[bot] = checkpoint
            await follow_deletions(scope, bot, states, checkpoint)
            raws = await read_candidates(bot, states, checkpoint)
            jobs += await select(bot, raws, states, datetime.fromisoformat(checkpoint["start"]), counts)

        pause = await store.read_pause(scope)
        if pause:
            print(PAUSED.format(since=pause["since"][:16]))
            return

        cost, complete = await process_all(jobs, scope, run_id, cost, counts)
        if complete:
            for bot, checkpoint in checkpoints.items():
                # When the run started, not ended: a conversation can change while the run is active
                await store.save_checkpoint(
                    scope, bot, started.isoformat(), checkpoint["start"], checkpoint["compared_on"]
                )
        else:
            await store.save_pause(scope, cost)
            print(PAUSED.format(since=store.now().isoformat()[:16]))
        await store.save_run(scope, run_id, started, dict(counts), cost, complete)
        print_result(counts, cost, started)
        if complete and scope == "real":
            await reports.create_due_reports()  # never from half of the data
    finally:
        await store.release_lock(scope, run_id)


def print_result(counts: Counter, cost: float, started: datetime) -> None:
    """One line about the run."""
    by_status = ", ".join(f"{count} {status}" for status, count in sorted(counts.items())) or "nothing new"
    seconds = (store.now() - started).total_seconds()
    print(f"{by_status}. {cost:.2f} US dollars, {seconds:.0f} seconds")


# --- commands ---


async def confirm_deletes(scope: str, bot: str) -> bool:
    """A person says that the missing conversations were really deleted. False if nothing is waiting."""
    waiting = await store.read_deletion(scope, bot)
    if not waiting:
        return False
    await store.save_deletion(scope, bot, waiting["missing"], waiting["stored"], confirmed=True)
    return True


async def retry(key: str) -> bool:
    """Let the next run try a conversation again. False if it isn't set aside or held back."""
    record = await store.read_record(key)
    if not record or record["status"] not in ("set_aside", "held"):
        return False
    await store.forget_hash(key)
    return True


async def list_to_analyze_again(bots: tuple[str, ...]) -> list[str]:
    """The keys of all results that no person has reviewed."""
    keys = []
    for bot in bots:
        for key, state in (await store.list_states(bot)).items():
            if state["status"] in ("counted", "review") and not state["reviewed_by"]:
                keys.append(key)
    return keys


async def analyze_again(scope: str, bots: tuple[str, ...], keys: list[str]) -> None:
    """Mark these results, and let the next run read everything. Old results count until they are replaced."""
    for key in keys:
        await store.forget_hash(key)
    for bot in bots:
        checkpoint = await store.read_checkpoint(scope, bot)
        if checkpoint:
            await store.save_checkpoint(scope, bot, None, checkpoint["start"], checkpoint["compared_on"])


def outage_message(error: Exception) -> str | None:
    """What to tell the user if a service is down or the sign-in has expired. None for any other error."""
    if isinstance(error, (ClientAuthenticationError, openai.AuthenticationError)):
        return NOT_SIGNED_IN
    no_connection = (ServiceRequestError, ServiceResponseError, openai.APIConnectionError)
    is_down = isinstance(error, (*no_connection, openai.RateLimitError, openai.InternalServerError))
    if isinstance(error, HttpResponseError):
        is_down = error.status_code in (408, 429) or (error.status_code or 0) >= 500
    if is_down:
        return SERVICE_DOWN.format(type=type(error).__name__)
    return None


async def run_once(start: datetime | None = None) -> int:
    """One run with messages for the user. Returns the exit code."""
    try:
        await run(start=start)
        return 0
    except store.RunActive:
        print(RUN_ACTIVE)
        return 1
    except Exception as error:  # noqa: BLE001 - its message can hold text, so Python must not print it
        print(outage_message(error) or f"The run failed: {type(error).__name__}")
        if not outage_message(error):
            traceback.print_tb(error.__traceback__)  # where it failed, but not the message, which can hold text
        return 1


async def watch() -> None:
    """A run every RUN_EVERY_MINUTES until someone stops it."""
    while True:
        await run_once()
        await asyncio.sleep(RUN_EVERY_MINUTES * 60)


async def main(args: argparse.Namespace) -> int:
    """Do what the command says. Returns the exit code."""
    try:
        if args.start:
            for bot in source.BOTS:
                if await store.read_checkpoint("real", bot):
                    print("--start works only before the first run.")
                    return 1
        if args.continue_run:
            await store.delete_pause("real")
        if args.confirm_deletes and not await confirm_deletes("real", args.confirm_deletes):
            print(f"No deletions of {args.confirm_deletes} wait for a confirmation.")
            return 1
        if args.retry and not await retry(args.retry):
            print(f"{args.retry} isn't set aside or held back.")
            return 1
        if args.again:
            keys = await list_to_analyze_again(source.BOTS)
            if input(f"Analyze {len(keys)} conversations again? This costs money. [y/N] ") != "y":
                return 1
            await analyze_again("real", source.BOTS, keys)
        if args.watch:
            await watch()
        return await run_once(args.start)
    finally:
        await close_all()


def read_start(text: str) -> datetime:
    """The date of --start. It can't be older than we may keep conversations."""
    start = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
    if start < store.now() - timedelta(days=KEEP_DAYS):
        raise argparse.ArgumentTypeError(f"can't be more than {KEEP_DAYS} days ago")
    return start


def read_arguments(arguments: list[str]) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(prog="python -m aica.collect")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--watch", action="store_true", help="a run every 15 minutes")
    choice.add_argument("--start", type=read_start, help="first run only: the oldest end date, such as 2026-11-01")
    choice.add_argument("--continue", action="store_true", dest="continue_run", help="end the pause")
    choice.add_argument("--confirm-deletes", choices=source.BOTS, help="the missing conversations were deleted")
    choice.add_argument("--retry", metavar="KEY", help="try a set-aside or held conversation again")
    choice.add_argument("--again", action="store_true", help="analyze everything again that nobody has reviewed")
    return parser.parse_args(arguments)


if __name__ == "__main__":
    sys.exit(asyncio.run(main(read_arguments(sys.argv[1:]))))
