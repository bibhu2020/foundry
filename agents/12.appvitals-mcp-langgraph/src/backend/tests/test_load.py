"""Loading a few days of the made-up data."""

import asyncio
from collections import defaultdict
from datetime import timedelta

import pytest
from appvitals import collect, scoring, store
from simulated import load, servers


@pytest.fixture
def world(containers, clock, monkeypatch):
    """Only 5 days instead of 91, and an empty database."""
    monkeypatch.setattr(load, "DAYS", 5)
    monkeypatch.setattr(servers, "problems", {})
    monkeypatch.setattr(servers, "known_start", None)
    monkeypatch.setattr(servers, "clock", clock.now)
    monkeypatch.setattr(collect, "source_locks", defaultdict(asyncio.Lock))
    monkeypatch.setattr(scoring, "last_statuses", {})
    return containers


def run(replace=False):
    return asyncio.run(load.load(replace))


def days_of(containers):
    return sorted({day for _, day in containers["scores"].items})


def test_load(world, clock):
    assert run() == "Loaded."
    assert days_of(world) == ["2026-12-23", "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"]
    assert len(world["scores"].items) == 5 * 42
    start = world["state"].items["samples", "start"]
    assert (start["first_day"], start["unfinished"]) == ("2026-12-23", False)
    assert ("lock", "lock") not in world["state"].items
    result = world["scores"].items["contoso-checkout", "2026-12-27"]
    assert result["calculated_at"] == clock.time.isoformat()  # today only up to now


def test_refuses_to_replace(world, capsys):
    run()
    before = dict(world["scores"].items)
    assert run() == load.DATA_EXISTS
    assert world["scores"].items == before
    assert run(replace=True) == "Loaded."
    assert "Deleted" in capsys.readouterr().out


def test_refuses_data_that_was_not_loaded(world):
    asyncio.run(world["feedback"].create_item({"id": "stars", "user_id": "u"}))
    assert run() == load.DATA_EXISTS
    assert len(world["feedback"].items) == 1


def test_backend_is_running(world, clock):
    expires_at = (clock.time + timedelta(minutes=3)).isoformat()
    lock = {"id": "lock", "scope": "lock", "owner": "other", "expires_at": expires_at}
    asyncio.run(world["state"].create_item(lock))
    assert run() == load.LOCKED
    assert world["scores"].items == {}


def test_stop_and_load_again(world, monkeypatch):
    update = scoring.update_results
    days = []

    async def stop_on_day_4(app_ids, now):
        days.append(now)
        if len(days) == 4:
            raise ConnectionError
        await update(app_ids, now)

    monkeypatch.setattr(scoring, "update_results", stop_on_day_4)
    with pytest.raises(ConnectionError):
        run()
    assert len(days_of(world)) == 3
    assert world["state"].items["samples", "start"]["unfinished"]
    assert ("lock", "lock") not in world["state"].items

    monkeypatch.setattr(scoring, "update_results", update)
    assert run() == "Loaded."  # without --replace
    assert len(world["scores"].items) == 5 * 42


def test_snapshot_that_would_have_expired(world, clock, monkeypatch):
    """Loading at 23:45 UTC: the snapshots of day 1 are 90 days old and aren't saved."""
    monkeypatch.setattr(load, "DAYS", 91)
    clock.time = clock.time.replace(hour=23, minute=45)
    update = scoring.update_results

    async def stop_after_day_2(app_ids, now):
        await update(app_ids, now)
        if len(days_of(world)) == 2:
            raise ConnectionError

    monkeypatch.setattr(scoring, "update_results", stop_after_day_2)
    with pytest.raises(ConnectionError):
        run()
    first, second = days_of(world)
    assert world["scores"].items["search", first]["scores"]["security"]["state"] == "no_data"
    assert world["scores"].items["search", second]["scores"]["security"]["state"] == "ok"


@pytest.mark.parametrize("sources_before", [0, 3, 6])
def test_computer_was_asleep(world, clock, monkeypatch, capsys, sources_before):
    """The lock expires on day 3, before, between or after the collections. Only this day is repeated."""
    assert run() == "Loaded."
    without_sleep = earlier_days(world)
    collect_source = collect.collect_source
    calls = []

    async def sleep_once(plan, now, waits):
        calls.append(plan.source)
        if len(calls) == 2 * 6 + sources_before:
            clock.time += timedelta(minutes=10)
        return await collect_source(plan, now, waits=waits)

    monkeypatch.setattr(collect, "collect_source", sleep_once)
    assert run(replace=True) == "Loaded."
    assert capsys.readouterr().out.count("Repeating this day") == 1
    assert earlier_days(world) == without_sleep
    assert len(without_sleep) == 4 * 242
    assert len(world["scores"].items) == 5 * 42


def earlier_days(containers):
    """The snapshots of all days but today, without what depends on the time of saving."""
    found = {}
    for place, item in containers["snapshots"].items.items():
        if not item["collected_at"].startswith("2026-12-27"):
            found[place] = {key: value for key, value in item.items() if key not in ("ttl", "_etag")}
    return found


def test_deleting_takes_longer_than_the_lock_lasts(world, clock, monkeypatch):
    asyncio.run(store.take_lock())
    for number in range(500):
        asyncio.run(world["feedback"].create_item({"id": str(number), "user_id": "u"}))
    delete = world["feedback"].delete_item

    async def slow(*args, **options):
        clock.time += timedelta(seconds=2)
        await delete(*args, **options)

    monkeypatch.setattr(world["feedback"], "delete_item", slow)
    assert asyncio.run(store.delete_everything()) == 500
