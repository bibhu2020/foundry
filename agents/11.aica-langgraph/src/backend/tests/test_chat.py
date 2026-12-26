"""The chat, with containers in memory, chosen filters and a scripted writer."""

import asyncio
from datetime import UTC, datetime

import pytest
from aica import chat, checks, reports
from aica.checks import Paragraph, Written
from aica.clients import Usage

from tests.samples import make_record

THIS_WEEK = "2026-W52"  # the clock says Monday, 21 December, 12:00
LAST_WEEK = "2026-W51"
COMPLAINT = {"product": "aks", "type": "complaint", "severity": "high", "text": "The upgrade failed"}
WISH = {"product": "storage", "type": "suggestion", "severity": "low", "text": "A preview"}


class World:
    """The containers, and what the model answers."""

    def __init__(self, containers, clock):
        self.containers = containers
        self.clock = clock
        self.filters = {}
        self.drafts = []  # after these, a good one
        self.refs = ["C1"]
        self.understood = ""  # what the model got to choose the filters
        self.asked = []  # what the writer got

    async def understand(self, model, shape, system, human):
        self.understood = human
        empty = {name: [] for name in chat.Filters.model_fields} | {"about_conversations": True}
        return chat.Filters(**empty | {"weeks": [LAST_WEEK]} | self.filters), Usage()

    async def write(self, model, shape, system, human):
        self.asked.append(human)
        text = self.drafts.pop(0) if self.drafts else "An answer."
        return Written(paragraphs=[Paragraph(text=text, refs=self.refs)]), Usage()

    def add(self, id, ended_at="2026-12-16T10:00:00+00:00", **options):
        record = make_record(id, **options) | {"id": "record", "ended_at": ended_at}
        asyncio.run(self.containers["conversations"].upsert_item(record))
        return record["conversation_key"]

    def answer(self, question="Why?", history=()):
        return asyncio.run(chat.answer(question, list(history)))


@pytest.fixture
def world(containers, clock, monkeypatch):
    world = World(containers, clock)
    monkeypatch.setattr(chat, "ask", world.understand)
    monkeypatch.setattr(checks, "ask", world.write)
    return world


# --- each end of the workflow ---


def test_not_about_the_conversations(world):
    world.filters = {"about_conversations": False}
    found = world.answer("What will the weather be?")
    assert found["paragraphs"] == [{"text": chat.NOT_ABOUT, "keys": []}]
    assert (found["figures"], found["notes"], found["conversations"], world.asked) == (None, [], [], [])


def test_nothing_found(world):
    world.add("1")
    world.filters = {"bots": ["ask-microsoft"], "products": ["aks"], "only": ["high_frustration"]}
    [paragraph] = world.answer()["paragraphs"]
    assert paragraph["text"] == (
        "The data has no answer to this. I looked at 14 Dec to 20 Dec 2026 with these filters: "
        "Ask Microsoft, Azure Kubernetes Service, high frustration."
    )
    assert world.asked == []


def test_answer_with_links(world):
    key = world.add("1", feedback=[COMPLAINT])
    world.add("2", status="review", feedback=[COMPLAINT])
    world.filters = {"products": ["aks"], "feedback_types": ["complaint"]}
    world.drafts = ["1 complaint [C1]."]
    found = world.answer()
    assert found["paragraphs"] == [{"text": "1 complaint.", "keys": [key]}]
    assert found["conversations"] == [key]
    assert found["figures"]["matching"] == {"period": 1, "before": 0, "by_week": {LAST_WEEK: 1}}
    assert found["figures"]["filters"] == "Azure Kubernetes Service, complaint"
    [material] = world.asked
    assert "Weeks: 2026-W51 (last week, complete)" in material
    assert "complaint about Azure Kubernetes Service, severity high: The upgrade failed" in material
    assert key not in material


def test_second_draft_and_no_text(world):
    key = world.add("1")
    world.drafts = ["There were 77."]
    assert world.answer()["paragraphs"][0]["text"] == "An answer."
    assert "The number 77 is not in the figures." in world.asked[1]
    world.drafts = ["There were 77.", "There were 78."]
    found = world.answer()
    assert found["paragraphs"] == [{"text": chat.CHECK_FAILED, "keys": [key]}]
    assert found["figures"]["period"]["all"]["counted"] == 1


def test_references(world):
    key = world.add("1")
    other = world.add("2")
    world.refs = ["figures", "Ask Microsoft", "[C1]"]
    assert len(world.answer()["paragraphs"][0]["keys"]) == 1
    world.refs = ["figures"]  # no conversation is left, so all that were found are linked
    assert sorted(world.answer()["paragraphs"][-1]["keys"]) == sorted([key, other])
    assert len(world.asked) == 2
    world.refs = ["C9"]
    assert world.answer()["paragraphs"][0]["text"] == chat.CHECK_FAILED
    assert "The reference C9 does not exist." in world.asked[-1]


# --- weeks ---


def test_unfinished_week(world):
    world.add("1", week=THIS_WEEK, ended_at="2026-12-21T09:00:00+00:00")
    world.add("2", ended_at="2026-12-14T11:59:00+00:00")
    world.add("3", ended_at="2026-12-14T12:01:00+00:00")  # later than now, a week ago
    world.filters = {"weeks": [THIS_WEEK], "compare_with": [LAST_WEEK]}
    found = world.answer()
    assert found["figures"]["matching"] == {"period": 1, "before": 1, "by_week": {LAST_WEEK: 1, THIS_WEEK: 1}}
    assert found["figures"]["changes"]["all"]["counted"] == 0
    assert found["notes"] == [chat.WEEK_NOT_OVER]
    assert f"Note: {chat.WEEK_NOT_OVER}" in world.asked[0]


def test_unknown_weeks_from_the_model(world):
    world.add("1")
    world.filters = {"weeks": ["2031-W01", "last week"], "compare_with": ["2031-W01"]}
    found = world.answer()
    assert found["figures"]["weeks"] == ["14 Dec to 20 Dec 2026", "21 Dec to 27 Dec 2026"]
    assert found["figures"]["changes"] is None


def test_a_week_is_not_compared_with_itself(world):
    world.add("1")
    world.filters = {"compare_with": [LAST_WEEK]}
    assert world.answer()["figures"]["compare_with"] == []


def test_old_week(world):
    world.add("1", week="2026-W30")
    asyncio.run(reports.create_report("2026-W30"))
    world.asked.clear()
    world.filters = {"weeks": ["2026-W30"], "bots": ["ask-microsoft"]}
    world.refs = []
    found = world.answer()
    assert "- 2026-W30: 2026-07-20 to 2026-07-26" in world.understood
    assert found["notes"] == ["Single conversations from 20 Jul to 26 Jul 2026 are no longer available."]
    assert (found["conversations"], found["paragraphs"][0]["text"]) == ([], "An answer.")
    [old] = found["figures"]["old_weeks"]
    assert (old["week"], list(old["figures"])) == ("2026-W30", ["ask-microsoft"])
    assert "Figures of 2026-W30 from its report:" in world.asked[0]


def test_old_week_with_another_filter(world):
    world.add("1", week="2026-W30")
    asyncio.run(reports.create_report("2026-W30"))
    world.filters = {"weeks": ["2026-W30"], "moods": ["neutral"]}
    found = world.answer()
    assert found["paragraphs"][0]["text"].startswith("The data has no answer to this.")
    assert len(found["notes"]) == 1


def test_no_comparison_with_an_old_week(world):
    world.add("1")
    world.add("2", week="2026-W30")
    asyncio.run(reports.create_report("2026-W30"))
    world.filters = {"compare_with": ["2026-W30"]}
    found = world.answer()
    assert found["figures"]["changes"] is None
    assert found["figures"]["matching"]["by_week"] == {LAST_WEEK: 1}
    assert [old["week"] for old in found["figures"]["old_weeks"]] == ["2026-W30"]


@pytest.mark.parametrize(("week", "old"), [("2026-W39", False), ("2026-W38", True)])
def test_a_week_that_has_partly_expired_is_old(clock, week, old):
    clock.time = datetime(2026, 12, 20, tzinfo=UTC)  # 90 days after Monday, 21 September, of week 39
    assert chat.is_old(week) == old


# --- filters ---


def make_filters(**values):
    empty = {name: [] for name in chat.Filters.model_fields} | {"about_conversations": True}
    return chat.Filters(**empty | values)


def test_matches():
    buying = {"signals": ["asks_price"], "competitors": ["AWS"], "product": "sql_database"}
    answers = {"unsupported": [{"page": "x"}], "missing_topics": [{"product": "backup", "topic": "undo"}]}
    record = make_record(feedback=[COMPLAINT, WISH], buying=buying, answers=answers, wrongly_declined=True)
    assert chat.matches(record, make_filters())
    for product in ("aks", "storage", "sql_database", "backup"):
        assert chat.matches(record, make_filters(products=[product]))
    assert chat.matches(record, make_filters(only=["wrongly_declined", "buying_interest", "unsupported_claims"]))
    assert not chat.matches(record, make_filters(only=["wrongly_declined", "high_frustration"]))
    assert not chat.matches(record, make_filters(products=["onedrive"]))
    # The complaint is about AKS, and the suggestion about Blob Storage
    assert chat.matches(record, make_filters(products=["storage"], feedback_types=["suggestion"]))
    assert not chat.matches(record, make_filters(products=["storage"], feedback_types=["complaint"]))
    for name, value in {"bots": "store-assistant", "intents": "how_to", "outcomes": "not_solved"}.items():
        assert not chat.matches(record, make_filters(**{name: [value]}))
    assert not chat.matches(record, make_filters(moods=["negative"]))


def test_search_words_only_sort(world, monkeypatch):
    world.add("1", summary="Asked for a refund", ended_at="2026-12-15T10:00:00+00:00")
    world.add("2", summary="Asked for a price", ended_at="2026-12-16T10:00:00+00:00")
    world.add("3", summary="Asked for help", ended_at="2026-12-17T10:00:00+00:00")
    world.filters = {"search_words": ["Refund"]}
    found = world.answer()
    order = [f"ask-microsoft_{id}" for id in ("1", "3", "2")]
    assert found["conversations"] == order
    assert found["figures"]["with_search_words"] == 1
    monkeypatch.setattr(chat, "CHAT_MAX_CONVERSATIONS", 2)
    assert world.answer()["conversations"] == order[:2]


# --- what the models read ---


def test_history(world):
    world.add("1")
    turns = [{"question": f"Question {number}", "answer": f"Answer {number}"} for number in range(4)]
    world.answer("And now?", turns)
    for text in (world.understood, world.asked[0]):
        assert "Question 0" not in text
        assert "Earlier question: Question 3\nEarlier answer: Answer 3\nQuestion: And now?" in text


def test_weeks_and_names_are_not_wrong_numbers(world):
    world.add("1")
    world.drafts = ["In 2026-W51, W51 and week 51, someone used Windows 11."]
    assert world.answer()["paragraphs"][0]["text"].startswith("In 2026-W51")
    assert len(world.asked) == 1


def test_nothing_is_saved(world):
    world.add("1")
    writes = {name: container.writes for name, container in world.containers.items()}
    world.answer()
    assert {name: container.writes for name, container in world.containers.items()} == writes
