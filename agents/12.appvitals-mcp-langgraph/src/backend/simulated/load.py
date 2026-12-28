"""Loads the 13 weeks of made-up data by replaying them: each day, all sources are collected and scored.

python -m simulated.load             refuses if there is any data
python -m simulated.load --replace   deletes all data of AppVitals first, also reports and feedback

It takes the lock, so the backend must not be running. If it stops halfway, start it again: it begins anew.
"""

import argparse
import asyncio
import time
from datetime import UTC, datetime, timedelta
from datetime import time as time_of_day

from appvitals import collect, scoring, store
from appvitals.catalog import get_apps
from appvitals.clients import close_all
from appvitals.plans import load_plans

from simulated import servers

DAYS = 91  # the last one is today
READ_AT = time_of_day(23, 30)  # UTC

LOCKED = "Stop the backend first."
DATA_EXISTS = "Data exists already. Add --replace to delete all of it, also reports and feedback."


async def load(replace: bool) -> str:
    """Load everything. Returns a message for the user."""
    if not await store.take_lock():
        return LOCKED
    try:
        if not replace and not await store.is_unfinished() and not await store.is_empty():
            return DATA_EXISTS
        deleted = await store.delete_everything()
        if deleted:
            print(f"Deleted {deleted} items")

        first_day = store.now().date() - timedelta(days=DAYS - 1)
        await store.save_start(first_day.isoformat(), unfinished=True)
        servers.known_start = None  # so that the servers read the new date
        for day in range(1, DAYS + 1):
            started = time.monotonic()
            if not await store.take_lock():
                return LOCKED
            moment = datetime.combine(first_day + timedelta(days=day - 1), READ_AT, UTC)
            if day == DAYS:
                moment = store.now()
            try:
                await load_day(moment)
            except store.NoLock:  # the computer was asleep, so the lock has expired
                print(f"Day {day}: the lock had expired. Repeating this day", flush=True)
                if not await store.take_lock():
                    return LOCKED
                await load_day(moment)  # saves the same items again
            print(f"Day {day} of {DAYS}: {moment:%Y-%m-%d}, {time.monotonic() - started:.1f} seconds", flush=True)
        await store.save_start(first_day.isoformat(), unfinished=False)
        return "Loaded."
    finally:
        servers.clock = store.now
        await store.release_lock()


async def load_day(moment: datetime) -> None:
    """Collect all sources as they were at this moment, and calculate the scores."""
    servers.clock = lambda: moment
    for source, plan in load_plans().items():
        if source not in servers.SERVERS:
            continue
        # The client accepts a server object instead of an address. So the replay needs no HTTP
        plan = plan.model_copy(update={"server": servers.SERVERS[source]})
        await collect.collect_source(plan, moment, waits=())
        waiting = (await store.read_source_state(source))["waiting"]
        if waiting:  # reject it, as a person would
            await collect.decide(source, waiting["collection"], accept=False, now=moment)
    await scoring.update_results(list(get_apps()), moment)


async def run(replace: bool) -> str:
    """Load, and close the connections."""
    try:
        return await load(replace)
    finally:
        await close_all()


def main() -> None:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Load the made-up data")
    parser.add_argument("--replace", action="store_true", help="delete all data of AppVitals first")
    message = asyncio.run(run(parser.parse_args().replace))
    print(message)
    if message != "Loaded.":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
