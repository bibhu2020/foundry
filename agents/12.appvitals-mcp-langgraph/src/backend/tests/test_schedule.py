"""When a source is due, and what happens every minute."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from appvitals import reports, schedule, scoring, store, views
from appvitals.plans import load_plans

PLANS = load_plans()


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


# --- slots ---


@pytest.mark.parametrize(
    ("rule", "now", "slot"),
    [
        ("hourly", at(27, 0, 0), at(27, 0)),
        ("hourly", at(27, 23, 59), at(27, 23)),
        ("every 4 hours", at(27, 3, 59), at(27, 0)),
        ("every 4 hours", at(27, 4), at(27, 4)),
        ("every 4 hours", at(27, 23, 59), at(27, 20)),
        ("daily 02:00", at(27, 1, 59), at(26, 2)),
        ("daily 02:00", at(27, 2), at(27, 2)),
        ("daily 23:30", at(27, 0), at(26, 23, 30)),
    ],
)
def test_latest_slot(rule, now, slot):
    assert schedule.latest_slot(rule, now) == slot


def state(**changes):
    return {"completed_at": at(27, 10, 1).isoformat(), "next_try_at": None, "forced": False, **changes}


def test_due_once_in_each_slot():
    assert not schedule.is_due(state(), PLANS["icm"], at(27, 10, 59))
    assert schedule.is_due(state(), PLANS["icm"], at(27, 11))


def test_due_after_a_long_break():
    assert schedule.is_due(state(completed_at=at(20, 10).isoformat()), PLANS["s360"], at(27, 1))


def test_due_if_never_read():
    assert schedule.is_due(state(completed_at=None), PLANS["s360"], at(27, 1))


def test_forced_is_due_at_once():
    assert schedule.is_due(state(forced=True), PLANS["icm"], at(27, 10, 2))


def test_after_a_failure_it_waits():
    failed = state(completed_at=None, forced=True, next_try_at=at(27, 11, 15).isoformat())
    assert not schedule.is_due(failed, PLANS["icm"], at(27, 11, 14))
    assert schedule.is_due(failed, PLANS["icm"], at(27, 11, 15))


# --- every minute ---


@pytest.fixture
def calls(two_apps, monkeypatch):
    """Collecting and calculating only write down that they were called."""
    calls = {"collected": [], "calculated": [], "reports": []}

    async def collect_source(plan, now):
        calls["collected"].append(plan.source)
        return ["a"]

    async def update_results(app_ids, now):
        calls["calculated"].append(sorted(app_ids))

    async def write_due_reports(now):
        calls["reports"].append(now)

    monkeypatch.setattr(schedule, "collect_source", collect_source)
    monkeypatch.setattr(scoring, "update_results", update_results)
    monkeypatch.setattr(reports, "write_due_reports", write_due_reports)
    return calls


async def tick_and_wait(now):
    await schedule.tick(now)
    await asyncio.gather(*schedule.tasks.values())


def test_first_tick_reads_everything(calls, clock):
    asyncio.run(tick_and_wait(clock.time))
    assert sorted(calls["collected"]) == sorted(PLANS)
    assert ["a", "b"] in calls["calculated"]
    assert calls["calculated"].count(["a"]) == 6  # after each collection


def test_no_lock_no_work(calls, containers, clock):
    async def run():
        until = (clock.time + timedelta(minutes=5)).isoformat()
        await containers["state"].create_item({"id": "lock", "scope": "lock", "owner": "other", "expires_at": until})
        await schedule.tick(clock.time)

    asyncio.run(run())
    assert calls == {"collected": [], "calculated": [], "reports": []}
    assert schedule.tasks == {}


def test_running_collection_is_not_started_again(calls, clock, monkeypatch):
    async def run():
        finish = asyncio.Event()

        async def slow(plan, now):
            calls["collected"].append(plan.source)
            await finish.wait()
            return []

        monkeypatch.setattr(schedule, "collect_source", slow)
        await schedule.tick(clock.time)
        await asyncio.sleep(0)
        await schedule.tick(clock.time)
        finish.set()
        await asyncio.gather(*schedule.tasks.values())

    asyncio.run(run())
    assert len(calls["collected"]) == len(PLANS)


def test_new_day_calculates_all(calls, clock, monkeypatch):
    monkeypatch.setattr(schedule, "is_due", lambda *_: False)
    monkeypatch.setattr(scoring, "changed_statuses", lambda *_: [])

    async def run():
        await schedule.tick(clock.time)
        await schedule.tick(clock.time + timedelta(minutes=1))
        clock.time += timedelta(days=1)
        await schedule.tick(clock.time)

    asyncio.run(run())
    assert calls["calculated"] == [["a", "b"], ["a", "b"]]


def test_one_failing_source_does_not_stop_the_others(calls, clock, monkeypatch, caplog):
    works = schedule.collect_source
    title = "title of" + " a record"  # in two pieces, because the log quotes this file

    async def collect_source(plan, now):
        if plan.source == "icm":
            raise ValueError(title)
        return await works(plan, now)

    monkeypatch.setattr(schedule, "collect_source", collect_source)
    asyncio.run(tick_and_wait(clock.time))
    assert len(calls["collected"]) == 5
    assert "ValueError" in caplog.text
    assert title not in caplog.text


def test_reports_once_an_hour(calls, clock):
    async def run():
        for minutes in (0, 1, 59, 60):
            await store.take_lock()
            await tick_and_wait(clock.time + timedelta(minutes=minutes))

    asyncio.run(run())
    assert calls["reports"] == [clock.time, clock.time + timedelta(hours=1)]


def test_failing_reports_do_not_stop_the_loop(calls, clock, monkeypatch, caplog):
    async def fail(now):
        raise ConnectionError

    monkeypatch.setattr(reports, "write_due_reports", fail)
    asyncio.run(tick_and_wait(clock.time))
    assert "ConnectionError" in caplog.text


def test_loop_goes_on_after_an_error(monkeypatch, clock):
    ticks = []

    async def tick(now):
        ticks.append(now)
        if len(ticks) == 3:
            raise asyncio.CancelledError
        raise ConnectionError

    monkeypatch.setattr(schedule, "tick", tick)
    monkeypatch.setattr(schedule, "TICK_SECONDS", 0)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(schedule.run_loop())
    assert len(ticks) == 3


def test_stop_cancels_running_collections(calls, clock, monkeypatch):
    async def forever(plan, now):
        await asyncio.sleep(3600)

    monkeypatch.setattr(schedule, "collect_source", forever)

    async def run():
        await schedule.tick(clock.time)
        await schedule.stop_tasks()

    asyncio.run(run())
    assert all(task.cancelled() for task in schedule.tasks.values())


# --- with real calculations ---


async def read_icm(clock, apps=("a", "b")):
    """The source was read now, and nothing has changed since the last time."""
    found = await store.read_source_state("icm")
    found["completed_at"] = clock.time.isoformat()
    for app_id in apps:
        found["apps"][app_id] = {
            "read_at": clock.time.isoformat(),
            "saved_on": clock.time.date().isoformat(),
            "hash": "x",
            "count": 0,
        }
    await store.save_source_state(found)


def test_source_becomes_stale_and_comes_back_unchanged(two_apps, clock, monkeypatch):
    monkeypatch.setattr(schedule, "write_reports", lambda now: asyncio.sleep(0))
    monkeypatch.setattr(schedule, "is_due", lambda *_: False)
    for app in two_apps.values():
        for source in ("slo", "ado", "s360", "governance", "web"):
            app.source_ids[source] = None

    async def state_after_tick():
        await schedule.tick(clock.time)
        result = await store.latest_result("a", clock.time.date().isoformat())
        return result["scores"]["reliability"]["state"]

    async def run():
        await store.take_lock()
        await read_icm(clock)
        for app_id in two_apps:
            snapshot = {"id": "c1", "app_id": app_id, "source": "icm", "collection": "c1", "status": "used"}
            snapshot |= {"collected_at": clock.time.isoformat(), "used_from": clock.time.isoformat(), "records": []}
            await store.save_snapshot(snapshot)
        states = [await state_after_tick()]
        clock.time += timedelta(hours=2, minutes=1)
        states.append(await state_after_tick())
        await read_icm(clock)
        states.append(await state_after_tick())
        return states

    assert asyncio.run(run()) == ["ok", "stale", "ok"]


def test_two_sources_finishing_together(two_apps, clock, monkeypatch):
    """The second calculation starts after the first, so it sees the data of both."""
    running = []
    works = scoring.update_result

    async def update_result(app, *rest):
        running.append(app.id)
        assert running.count(app.id) == 1
        await asyncio.sleep(0)
        await works(app, *rest)
        running.remove(app.id)

    async def collect_source(plan, now):
        return ["a", "b"]

    monkeypatch.setattr(scoring, "update_result", update_result)
    monkeypatch.setattr(schedule, "collect_source", collect_source)
    views.cache["results"] = "old"

    async def run():
        await store.take_lock()
        await asyncio.gather(*(schedule.collect_and_score(PLANS[source], clock.time) for source in ("icm", "slo")))
        return await store.latest_result("b", clock.time.date().isoformat())

    assert asyncio.run(run())["id"] == "2026-12-27"
    assert views.cache == {}
