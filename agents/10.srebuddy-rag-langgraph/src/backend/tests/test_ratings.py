"""Tests for saving ratings and for the ratings report."""

import asyncio
import json

import pytest
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from evals import ratings as report
from srebuddy import store

TURN = {
    "id": "a1",
    "conversation_id": "c1",
    "question": "Why?",
    "answer": "So.",
    "outcome": "answered",
    "sources": [{"title": "Restart", "url": "/api/documents/wiki/restart.md"}],
    "code_version": "abc",
}


class FakeRatings:
    """The ratings container."""

    def __init__(self):
        self.items = {}

    async def read_item(self, id, partition_key):
        if id not in self.items:
            raise CosmosResourceNotFoundError
        return dict(self.items[id])

    async def upsert_item(self, item):
        self.items[item["id"]] = item


def use(monkeypatch, turn: dict | None) -> FakeRatings:
    async def read_turn(user_id, answer_id):
        return turn

    fake = FakeRatings()
    monkeypatch.setattr(store, "ratings", fake)
    monkeypatch.setattr(store, "read_turn", read_turn)
    return fake


def rate(stars: int) -> bool:
    return asyncio.run(store.save_rating("me", "a1", stars))


def test_a_rating_keeps_a_copy_and_can_be_changed_after_the_turn_is_gone(monkeypatch):
    fake = use(monkeypatch, TURN)
    assert rate(2)
    use_later = fake.items
    fake = use(monkeypatch, None)  # compression has deleted the turn
    fake.items = use_later
    assert rate(5)
    assert (fake.items["a1"]["stars"], fake.items["a1"]["question"]) == (5, "Why?")


@pytest.mark.parametrize("turn", [None, {**TURN, "outcome": "needs_details"}])
def test_an_unknown_answer_or_a_clarifying_question_cant_be_rated(monkeypatch, turn):
    fake = use(monkeypatch, turn)
    assert not rate(3)
    assert fake.items == {}


def test_the_report_counts_answers_and_lists_low_ratings():
    all_counts = [
        {"answered": {"abc": 3}, "needs_details": {"abc": 9}},
        {"answered": {"abc": 1}, "not_found": {"d": 2}},
    ]
    answers = report.count_answers(all_counts)
    assert answers == {("answered", "abc"): 4, ("not_found", "d"): 2}

    text = report.write_report(answers, [{**TURN, "stars": 1}, {**TURN, "id": "a2", "question": "Fine?", "stars": 4}])
    lines = [line.split() for line in text.splitlines()]
    numbers = ["2.5", "1:", "1", "2:", "0", "3:", "0", "4:", "1", "5:", "0"]
    assert ["All", "6", "2", *numbers] in lines
    assert ["answered,", "abc", "4", "2", *numbers] in lines
    assert ["not_found,", "d", "2", "0"] in lines
    assert "1 of 5 stars: Why?" in text
    assert "Fine?" not in text


def test_the_report_works_without_ratings():
    assert "2 stars or fewer: 0" in report.write_report(report.count_answers([]), [])


def test_a_draft_never_contains_the_rated_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(report, "DRAFTS_DIR", tmp_path)
    report.save_draft({**TURN, "stars": 1})
    draft = json.loads((tmp_path / "question-a1.json").read_text())
    assert (draft["question"], draft["expected_facts"]) == ("Why?", [])
    assert "So." not in draft.values()
