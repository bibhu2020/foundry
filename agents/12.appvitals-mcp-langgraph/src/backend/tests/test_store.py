"""The lock: only one program at a time collects and writes reports."""

import asyncio
from datetime import timedelta

import pytest
from appvitals import store
from azure.cosmos.exceptions import CosmosAccessConditionFailedError


def other_lock(clock, minutes):
    """A lock of another program that expires after some minutes."""
    expires_at = (clock.time + timedelta(minutes=minutes)).isoformat()
    return {"id": "lock", "scope": "lock", "owner": "other", "expires_at": expires_at}


def test_free(containers, clock):
    assert not store.has_lock()
    assert asyncio.run(store.take_lock())
    assert store.has_lock()
    store.require_lock()


def test_taken(containers, clock):
    asyncio.run(containers["state"].create_item(other_lock(clock, 3)))
    assert not asyncio.run(store.take_lock())
    with pytest.raises(store.NoLock):
        store.require_lock()


def test_expired_lock_of_another_program(containers, clock):
    asyncio.run(containers["state"].create_item(other_lock(clock, -1)))
    assert asyncio.run(store.take_lock())
    assert containers["state"].items["lock", "lock"]["owner"] == store.OWNER


def test_two_at_once_when_free(containers, clock, monkeypatch):
    async def nothing_there(*args):
        return None

    asyncio.run(containers["state"].create_item(other_lock(clock, 3)))
    monkeypatch.setattr(store, "read_or_none", nothing_there)  # the other one came right after our look
    assert not asyncio.run(store.take_lock())
    assert not store.has_lock()


def test_two_at_once_when_expired(containers, clock, monkeypatch):
    async def old_version(*args):
        return {**other_lock(clock, -1), "_etag": "0"}

    asyncio.run(containers["state"].create_item(other_lock(clock, 3)))
    monkeypatch.setattr(store, "read_or_none", old_version)
    assert not asyncio.run(store.take_lock())
    assert containers["state"].items["lock", "lock"]["owner"] == "other"


def test_renew(containers, clock):
    asyncio.run(store.take_lock())
    clock.time += timedelta(minutes=4)
    assert asyncio.run(store.take_lock())
    clock.time += timedelta(minutes=4)
    assert store.has_lock()


def test_lock_stays_while_it_is_renewed(containers, clock, monkeypatch):
    """A collection that runs at the same time must not believe that the lock is lost."""
    asyncio.run(store.take_lock())
    read = store.read_or_none
    seen = []

    async def look(*args):
        seen.append(store.has_lock())
        return await read(*args)

    monkeypatch.setattr(store, "read_or_none", look)
    asyncio.run(store.take_lock())
    assert seen == [True]


def test_after_sleeping(containers, clock):
    asyncio.run(store.take_lock())
    clock.time += timedelta(hours=8)
    with pytest.raises(store.NoLock):
        store.require_lock()


def test_lost_while_sleeping(containers, clock):
    asyncio.run(store.take_lock())
    clock.time += timedelta(hours=8)
    asyncio.run(containers["state"].upsert_item(other_lock(clock, 3)))
    assert not asyncio.run(store.take_lock())
    asyncio.run(store.release_lock())
    assert containers["state"].items["lock", "lock"]["owner"] == "other"  # we delete only our own


def test_release(containers, clock):
    asyncio.run(store.take_lock())
    asyncio.run(store.release_lock())
    assert not store.has_lock()
    assert containers["state"].items == {}


def test_etag_conflict(containers):
    asyncio.run(containers["state"].create_item({"id": "a", "scope": "source"}))
    old = asyncio.run(containers["state"].read_item("a", partition_key="source"))
    asyncio.run(containers["state"].upsert_item({"id": "a", "scope": "source"}))
    with pytest.raises(CosmosAccessConditionFailedError):
        asyncio.run(containers["state"].replace_item("a", old, etag=old["_etag"], match_condition=None))


def test_first_day(containers):
    assert asyncio.run(store.read_first_day()) is None
    asyncio.run(containers["state"].create_item({"id": "start", "scope": "samples", "first_day": "2026-09-28"}))
    assert asyncio.run(store.read_first_day()) == "2026-09-28"


# --- expiry ---


def snapshot(collected_at):
    return {"id": "icm_1", "app_id": "a", "source": "icm", "status": "used", "collected_at": collected_at.isoformat()}


def test_ttl_is_what_is_left(containers, clock):
    asyncio.run(store.take_lock())
    asyncio.run(store.save_snapshot(snapshot(clock.time - timedelta(days=80))))
    assert containers["snapshots"].items["a", "icm_1"]["ttl"] == 10 * 24 * 3600


def test_expired_items_are_not_saved(containers, clock):
    asyncio.run(store.take_lock())
    asyncio.run(store.save_snapshot(snapshot(clock.time - timedelta(days=90))))
    asyncio.run(store.save_snapshot(snapshot(clock.time - timedelta(days=200))))
    assert containers["snapshots"].items == {}


def test_unknown_list_is_cut(containers, clock):
    asyncio.run(store.take_lock())
    asyncio.run(store.save_unknown("icm", [{"id": number} for number in range(300)], clock.time))
    item = containers["state"].items["unknown", "icm"]
    assert (item["count"], len(item["records"])) == (300, 200)


def test_nothing_is_saved_without_the_lock(containers, clock):
    for save in (
        store.save_snapshot(snapshot(clock.time)),
        store.save_source_state({"id": "icm", "scope": "source"}),
        store.save_unknown("icm", [], clock.time),
        store.save_run("icm_1", "collection", clock.time, {}),
    ):
        with pytest.raises(store.NoLock):
            asyncio.run(save)
    assert containers["state"].items == {}


def test_unknown_query(containers):
    with pytest.raises(KeyError):
        asyncio.run(store.run_query(containers["state"], "SELECT 1", {}))
