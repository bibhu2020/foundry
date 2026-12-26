"""Weekly reports, with containers in memory and a scripted writer."""

import asyncio
from datetime import UTC, datetime

import pytest
from aica import checks, reports, store
from aica.checks import Paragraph, Written
from aica.clients import Usage

from tests.samples import make_record

WEEK = "2026-W51"  # 14 to 20 December


class World:
    """The containers, and what the writer answers."""

    def __init__(self, containers, clock):
        self.containers = containers
        self.clock = clock
        self.drafts = []  # the texts that the writer returns; after that, a good one
        self.refs = ["C1", "C1"]
        self.asked = []

    async def ask(self, model, shape, system, human):
        self.asked.append(human)
        text = self.drafts.pop(0) if self.drafts else "Most asked for prices [C1]."
        return Written(paragraphs=[Paragraph(text=text, refs=self.refs)]), Usage(output_tokens=10)

    def add(self, *args, text="How much is it?", **options):
        record = make_record(*args, **options) | {"id": "record", "has_transcript": True}
        transcript = {
            "id": "transcript",
            "conversation_key": record["conversation_key"],
            "messages": [{"number": 1, "role": "customer", "text": text}],
        }
        for item in (record, transcript):
            asyncio.run(self.containers["conversations"].upsert_item(item))
        return record["conversation_key"]

    def create(self, week=WEEK):
        asyncio.run(reports.create_report(week))
        return self.report(week)

    def report(self, week=WEEK):
        return self.containers["reports"].items.get((week[:4], week))

    def state(self):
        return asyncio.run(reports.report_state(self.report()))


@pytest.fixture
def world(containers, clock, monkeypatch):
    world = World(containers, clock)
    monkeypatch.setattr(checks, "ask", world.ask)
    return world


def test_report(world):
    key = world.add("c-1")
    held = world.add("c-2", status="held")
    report = world.create()
    nothing = [{"text": "Nothing to report this week.", "keys": []}]
    assert report["texts"] == {
        "executive": [{"text": "Most asked for prices.", "keys": [key]}],
        "product_feedback": nothing,
        "content_gaps": nothing,
        "ai_risks": nothing,
    }
    assert report["figures"]["all"]["counted"] == 1
    assert (report["changes"], report["left_out_texts"]) == (None, [])
    assert report["keys"] == sorted([key, held])
    assert report["ttl"] == 364 * 86400 + 43200  # until 21 December 2027, 00:00


def test_what_the_writer_reads(world):
    world.add("c-1", summary="The customer asked twice.")
    world.create()
    [material] = world.asked
    assert "Week: 2026-W51" in material
    assert "There is no report for the week before" in material
    assert "C1 (Ask Microsoft, intent pricing, outcome solved, frustration none): The customer asked twice." in material
    assert "ask-microsoft_c-1" not in material  # it doesn't need the keys


def test_overview():
    records = [
        make_record(str(number), intent=intent) for number, intent in enumerate(["pricing"] * 3 + ["how_to"] * 2)
    ]
    records += [make_record("7", intent=intent) for intent in ("availability", "order_status")]
    records.append(make_record("8", status="held"))
    overview = reports.make_overview(reports.compute(records))
    assert overview[0].startswith(
        "Overview, All assistants: 8 conversations, 7 of them counted. Of the counted ones, 100%"
    )
    assert overview[3] == "Wanted most, Ask Microsoft: pricing (3), how to (2), availability (1), order status (1)"


def test_links_and_marks(world):
    keys = [world.add(f"c-{number}") for number in range(8)]
    world.refs = [f"C{number}" for number in range(1, 9)]
    world.drafts = ["Prices [C1, C2]. More [refs]."]
    [paragraph] = world.create()["texts"]["executive"]
    assert paragraph == {"text": "Prices. More.", "keys": keys[:5]}


def test_compared_with_the_saved_report(world):
    world.add("c-0", week="2026-W50")
    world.create("2026-W50")
    world.containers["conversations"].items.clear()  # expired
    world.add("c-1")
    world.add("c-2")
    world.drafts = ["1 more than last week."]
    report = world.create()
    assert report["changes"]["all"]["counted"] == 1
    assert report["texts"]["executive"][0]["text"] == "1 more than last week."


def test_second_draft(world):
    world.add("c-1", text="I have been waiting for this answer since last Monday")
    world.drafts = ["There were 77.", "They have been waiting for this answer since last Monday."]
    report = world.create()
    assert len(world.asked) == 2
    assert "The number 77 is not in the figures." in world.asked[1]
    assert report["texts"]["executive"] == []  # the second draft quotes the customer
    assert report["left_out_texts"] == ["executive"]
    assert report["figures"]["all"]["counted"] == 1


def test_nothing_to_report(world):
    world.add("c-1", status="held")
    assert world.create()["texts"]["executive"] == [{"text": "Nothing to report this week.", "keys": []}]
    assert world.asked == []


def test_chosen_conversations(monkeypatch):
    records = [
        make_record("1"),
        make_record("2", outcome="not_solved"),
        make_record("3", frustration="high"),
        make_record("4", "store-assistant"),
        make_record("5", "store-assistant", frustration="some"),
    ]
    chosen = [record["conversation_id"] for record in reports.choose_executive(records)]
    assert chosen == ["3", "5", "2", "4", "1"]
    monkeypatch.setattr(reports, "REPORT_MAX_SUMMARIES", 2)
    assert len(reports.choose_executive(records)) == 2


COMPLAINT = {"product": "m365_family", "type": "complaint", "severity": "high", "text": "The setup stops"}
WISH = {"product": "aks", "type": "suggestion", "severity": "low", "text": "A preview"}
CLAIM = {"page": "https://a.example/m365-family", "claim": "Six people can share it"}
GAP = {"product": "aks", "topic": "going back"}


def make_answers(unsupported=(), missing_topics=()):
    return {
        "claims_checked": 2,
        "not_checked": 0,
        "unsupported": list(unsupported),
        "missing_topics": list(missing_topics),
    }


def test_chosen_for_the_other_reports():
    records = [
        make_record("1"),
        make_record("2", feedback=[WISH]),
        make_record("3", feedback=[WISH, COMPLAINT]),
        make_record("4", answers=make_answers([CLAIM])),
        make_record("5", answers=make_answers([], [GAP])),
        make_record("6", answers=make_answers()),
        make_record("7", wrongly_declined=True),
        make_record("8", wrongly_redirected=True),
    ]

    def chosen(name):
        return [record["conversation_id"] for record in reports.REPORTS[name](records)]

    assert chosen("product_feedback") == ["3", "2"]
    assert chosen("content_gaps") == ["4", "5"]
    assert chosen("ai_risks") == ["4", "7", "8"]


def test_findings_in_the_material():
    labels = make_record(
        feedback=[COMPLAINT], answers=make_answers([CLAIM], [GAP]), wrongly_declined=True, wrongly_redirected=True
    )["labels"]
    claim = "claim not found on https://a.example/m365-family: Six people can share it"
    assert reports.describe_findings("executive", labels) == []
    assert reports.describe_findings("product_feedback", labels) == [
        "complaint about Microsoft 365 Family, severity high: The setup stops"
    ]
    assert reports.describe_findings("content_gaps", labels) == [
        "missing topic about Azure Kubernetes Service: going back",
        claim,
    ]
    assert reports.describe_findings("ai_risks", labels) == [claim, "wrongly declined", "wrongly redirected"]


def test_all_four_texts(world):
    key = world.add("c-1", feedback=[COMPLAINT], answers=make_answers([CLAIM]))
    report = world.create()
    assert list(report["texts"]) == ["executive", "product_feedback", "content_gaps", "ai_risks"]
    assert all(text == [{"text": "Most asked for prices.", "keys": [key]}] for text in report["texts"].values())
    assert report["left_out_texts"] == []
    assert sum("Found: complaint about Microsoft 365 Family" in material for material in world.asked) == 1


def test_each_report_gets_its_own_figures(world):
    world.add("c-0", week="2026-W50")
    world.create("2026-W50")
    world.asked.clear()
    answers = make_answers([CLAIM, CLAIM], [GAP])
    world.add("c-1", feedback=[COMPLAINT, WISH, WISH], answers=answers, wrongly_declined=True)
    world.create()
    executive, feedback, gaps, risks = world.asked
    assert "Wanted most" in executive and "solved_percent" in executive
    for material in (feedback, gaps, risks):
        assert "Wanted most" not in material and "solved_percent" not in material and "by_intent" not in material
    claims = "Claims checked: 2 (single claims, not conversations). "
    claims += "Not found on the page that they cite: 2 claims, which cite 1 different pages."
    start = "Overview, Ask Microsoft: 1 counted conversations."
    assert f"{start} Complaints: 1, suggestions: 2." in feedback
    assert f"{start} Missing topics: 1. {claims}" in gaps
    assert f"{start} Wrongly declined: 1, wrongly redirected: 0. {claims}" in risks


def test_changes_in_words(world):
    world.add("c-0", week="2026-W50", outcome="not_solved")
    world.add("c-1", "store-assistant", week="2026-W50")
    world.create("2026-W50")
    world.asked.clear()
    world.add("c-2", frustration="high", outcome="handed_to_person", feedback=[WISH])
    world.create()
    executive, feedback = world.asked
    assert (
        "Change, All assistants: solved down 50 points, didn't need a person down 100 points, "
        "high frustration up 100 points." in executive
    )
    assert "Change, Ask Microsoft: solved unchanged" in executive
    assert "Change, Store Assistant: solved can't be compared" in executive
    assert "Only percentages are in points" in feedback and "Change, All" not in feedback
    assert reports.show_direction(-1) == "down 1 point"


def test_a_number_from_another_report_is_wrong(world):
    for number in range(3):
        world.add(f"c-{number}", feedback=[COMPLAINT])
    world.drafts = ["Good.", "Of these, 100% were solved."]  # right, but not a figure of this report
    report = world.create()
    assert "The number 100 is not in the figures." in world.asked[-1]
    assert report["left_out_texts"] == []


def test_digits_in_a_page_address():
    figures = reports.compute([make_record("1", answers=make_answers([CLAIM]))])
    names = reports.names_with_digits(WEEK, figures)
    texts = (
        "See https://a.example/m365-family.",
        "See the m365-family page.",
        "About m365_family.",
        "Microsoft 365 apps",
    )
    for text in texts:
        assert checks.wrong_numbers(text, set(), names) == []
    assert checks.wrong_numbers("The 365 pages", set(), names) == ["365"]


# --- when ---


def test_due_weeks(world):
    for number, week in enumerate(("2026-W30", "2026-W49", "2026-W51", "2026-W52")):
        world.add(f"c-{number}", week=week)
    asyncio.run(reports.create_due_reports())
    assert sorted(week for _, week in world.containers["reports"].items) == ["2026-W49", "2026-W51"]
    asked = len(world.asked)
    asyncio.run(reports.create_due_reports())
    assert len(world.asked) == asked  # each one is written once


def test_waits_until_one_o_clock(world):
    world.add("c-1")
    world.clock.time = datetime(2026, 12, 21, 0, 59, tzinfo=UTC)
    asyncio.run(reports.create_due_reports())
    assert world.report() is None
    world.clock.time = datetime(2026, 12, 21, 1, tzinfo=UTC)
    asyncio.run(reports.create_due_reports())
    assert world.report()


# --- afterwards ---


def test_changed(world):
    world.add("c-1")
    world.create()
    assert world.state() == {"changed": False, "can_rebuild": True}
    world.add("c-1", outcome="not_solved")
    assert world.state() == {"changed": True, "can_rebuild": True}


def test_can_not_rebuild_without_all_conversations(world):
    key = world.add("c-1")
    world.add("c-2")
    world.create()
    asyncio.run(store.delete_conversation(key))
    assert world.state() == {"changed": False, "can_rebuild": False}


def test_rebuild_after_a_removal(world):
    key = world.add("c-1")
    world.add("c-2")
    world.create()
    asyncio.run(store.remove_conversation(key))
    assert world.state() == {"changed": True, "can_rebuild": True}
    report = world.create()
    assert report["figures"]["all"]["left_out"]["removed"] == 1
    assert world.state() == {"changed": False, "can_rebuild": True}
