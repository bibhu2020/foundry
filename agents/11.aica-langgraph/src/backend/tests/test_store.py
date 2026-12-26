"""Saving, deleting and locking, with containers in memory."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from aica import store
from aica.models import Message
from azure.cosmos.exceptions import CosmosBatchOperationError

KEY = "ask-microsoft_c-1"
ENDED = datetime(2026, 12, 20, 12, tzinfo=UTC)  # one day before the clock's time
DAY = 24 * 3600
MESSAGES = [Message(1, "customer", "I'm [PERSON]", ENDED, [])]

pytestmark = pytest.mark.usefixtures("clock")


def make_record(status="counted", **fields):
    record = {
        "conversation_key": KEY,
        "bot": "ask-microsoft",
        "conversation_id": "c-1",
        "status": status,
        "reason": "",
        "hash": "h1",
        "ended_at": ENDED.isoformat(),
        "may_contact": True,
        "attempts": 0,
        "labels": {"buying": {"company": "Fabrikam", "score": 40, "signals": ["asks_price"]}},
        "reviewed_by": None,
    }
    if status not in ("counted", "review"):
        record["labels"] = None
    return record | fields


def run(*steps):
    """Do these steps one after the other."""

    async def do_all():
        for step in steps:
            await step

    asyncio.run(do_all())


def stored(containers):
    return containers["conversations"].items


def save(status="counted", messages=MESSAGES, **fields):
    return store.save_conversation(make_record(status, **fields), messages)


def add_rating(containers, *keys):
    rating = {"id": "answer-1", "user_id": "u1", "conversation_keys": list(keys)}
    return containers["ratings"].upsert_item(rating)


def test_record_and_transcript(containers):
    run(save())
    record, transcript = stored(containers)[KEY, "record"], stored(containers)[KEY, "transcript"]
    assert record["has_transcript"]
    assert record["ttl"] == transcript["ttl"] == 89 * DAY
    assert transcript["messages"][0]["text"] == "I'm [PERSON]"


@pytest.mark.parametrize("status", ["held", "failed", "set_aside", "empty"])
def test_no_old_result_beside_a_new_status(containers, status):
    run(save(), save(status, None))
    assert list(stored(containers)) == [(KEY, "record")]
    record = stored(containers)[KEY, "record"]
    assert (record["status"], record["labels"], record["has_transcript"]) == (status, None, False)


def test_result_after_a_failure(containers):
    run(save("failed", None), save())
    assert stored(containers)[KEY, "record"]["status"] == "counted"
    assert (KEY, "transcript") in stored(containers)


def test_ttl_is_never_zero(containers, clock):
    clock.time = ENDED + timedelta(days=200)
    run(save())
    assert stored(containers)[KEY, "record"]["ttl"] == 1


def test_removed_stays_removed(containers):
    later = (ENDED + timedelta(hours=12)).isoformat()
    run(save(), store.remove_conversation(KEY), save(ended_at=later))
    assert list(stored(containers)) == [(KEY, "record")]
    record = stored(containers)[KEY, "record"]
    assert (record["status"], record["reason"]) == ("removed", "2026-12-21")
    assert (record["labels"], record["hash"]) == (None, "")
    assert record["ttl"] == 89 * DAY + DAY // 2


def test_removed_while_a_run_saves(containers):
    run(save())
    containers["conversations"].before_batch = lambda: store.remove_conversation(KEY)
    run(save(hash="h2"))
    assert stored(containers)[KEY, "record"]["status"] == "removed"
    assert (KEY, "transcript") not in stored(containers)


def test_changed_while_a_run_saves(containers):
    run(save())
    containers["conversations"].before_batch = lambda: store.forget_hash(KEY)
    run(save(hash="h2"))
    assert stored(containers)[KEY, "record"]["hash"] == "h2"


def test_endless_conflict_is_an_error(containers, monkeypatch):
    async def always_too_late(operations, partition_key):
        raise CosmosBatchOperationError(0, {}, 412, "", [])

    monkeypatch.setattr(containers["conversations"], "execute_item_batch", always_too_late)
    with pytest.raises(CosmosBatchOperationError):
        run(save())


def test_delete_reaches_everything(containers):
    run(save(), add_rating(containers, "other", KEY), store.delete_conversation(KEY))
    assert stored(containers) == {}
    assert containers["ratings"].items == {}


def test_delete_leaves_other_ratings(containers):
    run(save("empty", None), add_rating(containers, "other"), store.delete_conversation(KEY))
    assert stored(containers) == {}
    assert len(containers["ratings"].items) == 1


def test_withdrawn_consent(containers):
    run(save(), add_rating(containers, KEY), store.withdraw_consent(KEY))
    assert list(stored(containers)) == [(KEY, "record")]
    record = stored(containers)[KEY, "record"]
    assert (record["status"], record["may_contact"], record["hash"]) == ("counted", False, "")
    assert record["labels"]["buying"] == {"company": None, "score": None, "signals": ["asks_price"]}
    assert containers["ratings"].items == {}


def test_withdrawn_consent_without_labels(containers):
    run(save("failed", None), store.withdraw_consent(KEY))
    assert not stored(containers)[KEY, "record"]["may_contact"]


def test_states_of_one_bot(containers):
    run(save(), save(conversation_key="test-bot_c-1", bot="test-bot"))
    assert list(asyncio.run(store.list_states("ask-microsoft"))) == [KEY]


# --- the lock ---


def test_one_run_at_a_time(containers):
    assert asyncio.run(store.take_lock("real", "run-1")) == 0
    with pytest.raises(store.RunActive):
        run(store.take_lock("real", "run-2"))
    run(store.take_lock("test", "run-2"), store.release_lock("real", "run-1"), store.take_lock("real", "run-2"))


def test_cost_of_a_crashed_run(containers, clock):
    run(store.take_lock("real", "run-1"), store.renew_lock("real", "run-1", 1.25))
    clock.time += timedelta(minutes=11)
    assert asyncio.run(store.take_lock("real", "run-2")) == 1.25
    assert containers["runs"].items["real", "lock"]["cost"] == 1.25


def test_lost_lock(containers, clock):
    run(store.take_lock("real", "run-1"))
    clock.time += timedelta(minutes=11)
    run(store.take_lock("real", "run-2"), store.release_lock("real", "run-1"))
    assert containers["runs"].items["real", "lock"]["run_id"] == "run-2"
    with pytest.raises(store.RunActive):
        run(store.renew_lock("real", "run-1", 1))


def test_what_a_run_leaves(containers, clock):
    run(store.save_run("real", "r1", clock.time, {"counted": 1}, 0.1, True))
    assert containers["runs"].items["real", "run-r1"]["ttl"] == 90 * DAY
    run(store.save_checkpoint("real", "ask-microsoft", None, "s", None), store.save_pause("real", 5.0))
    run(store.save_deletion("real", "ask-microsoft", 3, 4, confirmed=False))
    assert not any("ttl" in item for (_, id), item in containers["runs"].items.items() if id != "run-r1")
    run(store.delete_pause("real"), store.delete_pause("real"), store.delete_deletion("real", "ask-microsoft"))
    assert set(containers["runs"].items) == {("real", "run-r1"), ("real", "checkpoint-ask-microsoft")}


# --- ratings ---


def test_rating_again_replaces_it(containers):
    rating = {"kind": "report", "target": "2026-W51", "stars": 2}
    run(store.save_rating("me", rating), store.save_rating("me", rating | {"stars": 5}))
    run(store.save_rating("you", rating))
    assert asyncio.run(store.read_stars("me", "report", "2026-W51")) == 5
    assert asyncio.run(store.read_stars("you", "report", "2026-W51")) == 2
    assert asyncio.run(store.read_stars("me", "report", "2026-W50")) is None
    assert containers["ratings"].items["me", "report-2026-W51"]["ttl"] == 90 * DAY


def test_low_ratings(containers, clock):
    for number, stars in enumerate([1, 3, 2, 5], start=1):
        run(store.save_rating("me", {"kind": "report", "target": f"2026-W0{number}", "stars": stars}))
        clock.time += timedelta(days=1)
    found = asyncio.run(store.list_low_ratings(2))
    assert [rating["target"] for rating in found] == ["2026-W03", "2026-W01"]
