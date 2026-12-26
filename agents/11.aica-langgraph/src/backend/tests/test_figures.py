"""Weeks and counting."""

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from aica import figures

from tests.samples import make_record


@pytest.mark.parametrize(
    ("time", "week"),
    [
        (datetime(2026, 12, 20, 23, 59, 59, tzinfo=UTC), "2026-W51"),
        (datetime(2026, 12, 21, tzinfo=UTC), "2026-W52"),
        (datetime(2026, 12, 21, 1, tzinfo=timezone(timedelta(hours=2))), "2026-W51"),
        (datetime(2026, 12, 28, tzinfo=UTC), "2026-W53"),
        (datetime(2027, 1, 3, 23, tzinfo=UTC), "2026-W53"),
        (datetime(2027, 1, 4, tzinfo=UTC), "2027-W01"),
    ],
)
def test_week_of(time, week):
    assert figures.week_of(time) == week


def test_week_borders():
    assert figures.week_start("2026-W53") == date(2026, 12, 28)
    assert figures.previous("2027-W01") == "2026-W53"
    assert figures.previous("2027-W01", 2) == "2026-W52"
    assert not figures.is_over("2026-W51", datetime(2026, 12, 20, 23, tzinfo=UTC))
    assert figures.is_over("2026-W51", datetime(2026, 12, 21, tzinfo=UTC))


def test_empty_data():
    found = figures.compute([])
    assert list(found) == ["all"]
    assert (found["all"]["conversations"], found["all"]["solved_percent"], found["all"]["feedback"]) == (0, None, [])


@pytest.mark.parametrize(("part", "whole", "expected"), [(1, 8, 13), (1, 3, 33), (2, 3, 67), (0, 5, 0), (5, 5, 100)])
def test_percent(part, whole, expected):
    assert figures.percent(part, whole) == expected


def test_only_counted_records():
    records = [
        make_record("1"),
        make_record("2", outcome="handed_to_person", frustration="high", wrongly_declined=True),
        make_record("3", "store-assistant", intent="order_status"),
        make_record("4", status="review", outcome="not_solved", wrongly_declined=True),
        make_record("5", status="held"),
        make_record("6", status="failed"),
        make_record("7", status="set_aside"),
        make_record("8", status="removed"),
        make_record("9", status="empty"),
    ]
    found = figures.compute(records)
    assert list(found) == ["all", "ask-microsoft", "store-assistant"]
    everything = found["all"]
    assert (everything["conversations"], everything["counted"], everything["empty"]) == (8, 3, 1)
    assert everything["left_out"] == {"review": 1, "held": 1, "failed": 1, "set_aside": 1, "removed": 1}
    assert everything["by_intent"] == {"pricing": 2, "order_status": 1}
    assert everything["without_person_percent"] == 67
    assert everything["solved_percent"] == 67
    assert everything["high_frustration_percent"] == 33
    assert everything["refusals"] == [
        {"kind": "wrongly_declined", "count": 1, "keys": ["ask-microsoft_2"]},
        {"kind": "wrongly_redirected", "count": 0, "keys": []},
    ]
    assert found["store-assistant"]["by_intent"] == {"order_status": 1}


def test_feedback_buying_and_answers():
    complaint = {"product": "aks", "type": "complaint", "severity": "high"}
    wish = {"product": "aks", "type": "suggestion", "severity": "low"}
    buying = {"signals": ["asks_price", "asks_price"], "competitors": ["AWS"]}
    claim = {"page": "https://a.example/x"}
    answers = {
        "claims_checked": 3,
        "not_checked": 1,
        "unsupported": [claim, claim],
        "missing_topics": [{"product": "aks", "topic": "undo"}],
    }
    records = [
        make_record("1", feedback=[complaint, wish], buying=buying, answers=answers),
        make_record("2", feedback=[complaint]),
    ]
    found = figures.compute(records)["all"]
    keys = ["ask-microsoft_1", "ask-microsoft_2"]
    assert found["feedback"] == [complaint | {"count": 2, "keys": keys}, wish | {"count": 1, "keys": keys[:1]}]
    assert found["buying"] == {"conversations": 1, "signals": {"asks_price": 1}, "competitors": {"AWS": 1}}
    assert (found["claims_checked"], found["not_checked"]) == (3, 1)
    assert found["unsupported"] == [{"page": "https://a.example/x", "count": 2, "keys": keys[:1]}]
    assert found["missing_topics"] == [{"product": "aks", "count": 1, "topics": ["undo"], "keys": keys[:1]}]


def test_same_data_same_order():
    records = [make_record("1", intent="how_to"), make_record("2", intent="billing_subscription")]
    assert list(figures.compute(records)["all"]["by_intent"]) == ["billing_subscription", "how_to"]


def test_compare():
    complaint = {"product": "aks", "type": "complaint", "severity": "high"}
    before = figures.compute([make_record("1", outcome="not_solved"), make_record("2", "store-assistant")])
    now = figures.compute([make_record("3", intent="how_to", feedback=[complaint])])
    changes = figures.compare(now, before)
    assert changes["all"]["conversations"] == -1
    assert changes["all"]["solved_percent"] == 50
    assert changes["all"]["by_intent"] == {"how_to": 1, "pricing": -2}
    assert changes["all"]["feedback"] == {"aks complaint high": 1}
    assert changes["all"]["refusals"] == {"wrongly_declined": 0, "wrongly_redirected": 0}
    assert changes["store-assistant"]["conversations"] == -1
    assert changes["store-assistant"]["solved_percent"] is None
