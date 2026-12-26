"""Whole runs, with containers in memory and fixed results instead of masking and analysis."""

import asyncio
from argparse import ArgumentTypeError
from datetime import timedelta

import httpx
import openai
import pytest
from aica import analysis, collect, masking, reports, source, store
from aica.clients import UnusableAnswer, Usage
from aica.models import make_key
from azure.core.exceptions import ClientAuthenticationError, HttpResponseError, ServiceRequestError

BOT = "ask-microsoft"
LABELS = {"buying": None}
ONE_RECORD = Usage(language_records=1)  # 0.001 US dollars


class World:
    """The source, our containers, and what masking and analysis answer."""

    def __init__(self, containers, clock):
        self.containers = containers
        self.clock = clock
        self.analyzed = []  # IDs, in the order of the analysis
        self.masking_error = set()  # IDs
        self.analysis_error = {}  # ID -> exception
        self.status = {}  # ID -> status and reason
        self.reports = 0  # how often a run looked for due reports
        self.during_analysis = None  # called once: something happens while a run is active

    async def create_due_reports(self):
        self.reports += 1

    async def mask(self, conversation):
        if conversation.id in self.masking_error:
            raise masking.MaskingError(ONE_RECORD)
        return masking.Masked(conversation.messages, [], ONE_RECORD)

    async def analyze(self, conversation, masked):
        self.analyzed.append(conversation.id)
        if self.during_analysis:
            happens, self.during_analysis = self.during_analysis, None
            await happens()
        if conversation.id in self.analysis_error:
            raise self.analysis_error[conversation.id]
        status, reason = self.status.get(conversation.id, ("counted", ""))
        return analysis.Result(status, reason, LABELS if status != "held" else None, Usage())

    def write(self, id, text="Hi", minutes_ago=60, bot=BOT, status="ended", **fields):
        """The customer writes, and the bot saves it now."""
        sent_at = self.clock.time - timedelta(minutes=minutes_ago)
        raw = {
            "id": id,
            "bot": bot,
            "status": status,
            "consentToContact": False,
            "_ts": int(self.clock.time.timestamp()),
            "messages": [{"role": "user", "ts": sent_at.isoformat(), "text": text, "citations": []}],
        }
        asyncio.run(self.containers["source"].upsert_item(raw | fields))

    def delete(self, id, bot=BOT):
        del self.containers["source"].items[bot, id]

    def run(self, **options):
        """One run. Returns the IDs that it analyzed."""
        self.analyzed = []
        asyncio.run(collect.run(**options))
        return self.analyzed

    def record(self, id, bot=BOT):
        return self.containers["conversations"].items.get((make_key(bot, id), "record"))

    def status_of(self, id):
        return self.record(id)["status"]

    def has_transcript(self, id):
        return (make_key(BOT, id), "transcript") in self.containers["conversations"].items

    def run_item(self, id):
        return self.containers["runs"].items.get(("real", id))


@pytest.fixture
def world(containers, clock, monkeypatch):
    world = World(containers, clock)
    monkeypatch.setattr(masking, "mask", world.mask)
    monkeypatch.setattr(analysis, "analyze", world.analyze)
    monkeypatch.setattr(reports, "create_due_reports", world.create_due_reports)
    return world


# --- which conversations are read ---


def test_new_conversation(world):
    world.write("c-1")
    assert world.run() == ["c-1"]
    record = world.record("c-1")
    assert (record["status"], record["week"], record["attempts"]) == ("counted", "2026-W52", 0)
    assert world.has_transcript("c-1")
    assert world.run_item("lock") is None
    [log] = [item for (_, id), item in world.containers["runs"].items.items() if id.startswith("run-")]
    assert (log["counts"], log["complete"], log["cost"]) == ({"counted": 1}, True, 0.001)


def test_nothing_is_done_twice(world):
    world.write("c-1")
    assert world.run() == ["c-1"]
    assert world.run() == []


def test_open_conversation_waits(world):
    world.write("c-1", status="active", minutes_ago=5)
    assert world.run() == []
    assert world.record("c-1") is None
    world.clock.time += timedelta(minutes=26)
    assert world.run() == ["c-1"]


def test_continued_conversation(world):
    world.write("c-1")
    world.run()
    world.clock.time += timedelta(days=7)
    world.write("c-1", "Hi again", status="active", minutes_ago=1)
    assert world.run() == []
    assert world.record("c-1")["week"] == "2026-W52"  # the old result counts until the customer has finished
    world.write("c-1", "Hi again", minutes_ago=1)
    assert world.run() == ["c-1"]
    assert world.record("c-1")["week"] == "2026-W53"


def test_continued_conversation_fails(world):
    world.write("c-1")
    world.run()
    world.write("c-1", "Hi again")
    world.masking_error = {"c-1"}
    world.run()
    assert world.status_of("c-1") == "held"
    assert world.record("c-1")["labels"] is None
    assert not world.has_transcript("c-1")


def test_only_the_time_window_is_read(world):
    world.write("c-old", minutes_ago=91 * 24 * 60)
    world.write("c-1")
    assert world.run() == ["c-1"]
    world.clock.time += timedelta(hours=3)
    world.run()
    asyncio.run(store.delete_conversation(make_key(BOT, "c-1")))
    assert world.run() == []  # saved more than an hour before the checkpoint, so it isn't read again


def test_start_date(world):
    world.write("c-1", minutes_ago=3 * 24 * 60)
    world.write("c-2")
    assert world.run(start=world.clock.time - timedelta(days=1)) == ["c-2"]
    assert world.run() == []  # the start date is remembered


def test_empty_too_long_and_unreadable(world):
    world.write("c-1", "  ")
    world.write("c-2", "word " * 31_000)
    world.write("c-3", messages=None)
    assert world.run() == []
    assert world.status_of("c-1") == "empty"
    assert (world.status_of("c-2"), world.record("c-2")["reason"]) == ("set_aside", "too_long")
    assert (world.status_of("c-3"), world.record("c-3")["reason"]) == ("set_aside", "unreadable:messages")


def test_results(world):
    for id in ("c-1", "c-2"):
        world.write(id)
    world.status = {"c-1": ("review", "low_confidence"), "c-2": ("held", "personal_data_noticed:name:1")}
    world.run()
    assert world.status_of("c-1") == "review" and world.has_transcript("c-1")
    assert world.status_of("c-2") == "held" and not world.has_transcript("c-2")
    assert world.run() == []  # held back for personal data isn't tried again


# --- failures ---


def make_bad_request(code):
    response = httpx.Response(400, request=httpx.Request("POST", "https://test.invalid"))
    return openai.BadRequestError("refused", response=response, body={"code": code})


@pytest.mark.parametrize("error", [UnusableAnswer(Usage()), make_bad_request("invalid")])
def test_failed_three_times(world, error):
    world.write("c-1")
    world.analysis_error["c-1"] = error
    for status, attempts in (("failed", 1), ("failed", 2), ("set_aside", 3)):
        world.clock.time += timedelta(hours=2)
        assert world.run() == ["c-1"]
        assert (world.status_of("c-1"), world.record("c-1")["attempts"]) == (status, attempts)
        assert world.record("c-1")["reason"] == type(error).__name__
    assert world.run() == []

    del world.analysis_error["c-1"]
    assert asyncio.run(collect.retry(make_key(BOT, "c-1")))
    assert world.run() == ["c-1"]
    assert world.status_of("c-1") == "counted"


def test_refused_by_the_content_filter(world):
    world.write("c-1")
    world.analysis_error["c-1"] = make_bad_request("content_filter")
    assert world.run() == ["c-1"]
    assert (world.status_of("c-1"), world.record("c-1")["reason"]) == ("set_aside", "content_filter")
    assert not world.has_transcript("c-1")
    assert world.run() == []  # it would be refused again

    del world.analysis_error["c-1"]
    assert asyncio.run(collect.retry(make_key(BOT, "c-1")))
    assert world.run() == ["c-1"]
    assert world.status_of("c-1") == "counted"


def test_masking_error_three_times(world):
    world.write("c-1")
    world.masking_error = {"c-1"}
    for attempts in (1, 2, 3, 3):
        world.clock.time += timedelta(hours=2)
        world.run()
        record = world.record("c-1")
        assert (record["status"], record["reason"], record["attempts"]) == ("held", "masking_error", attempts)
    assert world.analyzed == []


def test_new_text_gets_new_attempts(world):
    world.write("c-1")
    world.analysis_error["c-1"] = UnusableAnswer(Usage())
    world.run()
    world.run()
    world.write("c-1", "Hi again")
    world.run()
    assert (world.status_of("c-1"), world.record("c-1")["attempts"]) == ("failed", 1)


def test_retry_only_where_it_helps(world):
    world.write("c-1")
    world.run()
    assert not asyncio.run(collect.retry(make_key(BOT, "c-1")))
    assert not asyncio.run(collect.retry("unknown"))


def test_outage(world):
    world.write("c-1")
    world.write("c-2")
    world.analysis_error["c-1"] = ServiceRequestError("no connection")
    with pytest.raises(ServiceRequestError):
        world.run()
    assert world.record("c-1") is None  # no attempt is counted
    assert world.status_of("c-2") == "counted"
    assert world.run_item(f"checkpoint-{BOT}")["value"] is None
    assert world.run_item("lock") is None
    world.analysis_error = {}
    assert world.run() == ["c-1"]


def test_another_run_is_active(world):
    asyncio.run(store.take_lock("real", "other"))
    with pytest.raises(store.RunActive):
        world.run()
    assert world.run_item("lock")["run_id"] == "other"


def test_messages_for_outages():
    assert collect.outage_message(ClientAuthenticationError("x")) == collect.NOT_SIGNED_IN
    assert "ServiceRequestError" in collect.outage_message(ServiceRequestError("x"))
    busy = HttpResponseError("x")
    busy.status_code = 503
    assert collect.outage_message(busy)
    busy.status_code = 400
    assert collect.outage_message(busy) is None
    assert collect.outage_message(KeyError("x")) is None


def test_unexpected_error_shows_no_text(world, capsys):
    world.write("c-1")
    world.analysis_error["c-1"] = ValueError("Dana Whitfield")
    assert asyncio.run(collect.run_once()) == 1
    output = capsys.readouterr()
    assert "ValueError" in output.out
    assert "Dana" not in output.out + output.err


# --- cost limit ---


def test_pause_and_continue(world, monkeypatch):
    monkeypatch.setattr(collect, "COST_LIMIT_USD", 0.01)  # 10 conversations
    for number in range(12):
        world.write(f"c-{number}")
    assert len(world.run()) == 10
    assert world.run_item("pause")["cost"] == pytest.approx(0.01)
    assert world.run_item(f"checkpoint-{BOT}")["value"] is None
    assert world.run() == []

    asyncio.run(store.delete_pause("real"))
    assert len(world.run()) == 2
    assert world.run_item("pause") is None


def test_pause_still_follows_the_source(world):
    for number in range(6):
        world.write(f"c-{number}", consentToContact=True)
    world.run()
    asyncio.run(store.save_pause("real", 5.0))
    world.clock.time += timedelta(days=1)
    world.delete("c-0")
    world.write("c-1", consentToContact=False)
    assert world.run() == []
    assert world.record("c-0") is None
    assert (world.record("c-1")["may_contact"], world.has_transcript("c-1")) == (False, False)

    asyncio.run(store.delete_pause("real"))
    assert world.run() == ["c-1"]
    assert world.has_transcript("c-1")


def test_cost_of_a_crashed_run_counts(world, monkeypatch):
    monkeypatch.setattr(collect, "COST_LIMIT_USD", 1.0)
    asyncio.run(store.take_lock("real", "crashed"))
    asyncio.run(store.renew_lock("real", "crashed", 1.0))
    world.clock.time += timedelta(minutes=11)
    world.write("c-1")
    assert world.run() == []
    assert world.run_item("pause")["cost"] == 1.0


# --- deletions, removal and consent ---


def test_deletion_once_a_day(world):
    for number in range(5):
        world.write(f"c-{number}")
    world.run()
    world.delete("c-0")
    world.run()
    assert world.record("c-0")  # compared today already
    world.clock.time += timedelta(days=1)
    world.run()
    assert world.record("c-0") is None and world.record("c-1")


def test_many_deletions_wait(world):
    for number in range(5):
        world.write(f"c-{number}")
    world.run()
    world.clock.time += timedelta(days=1)
    world.delete("c-0")
    world.delete("c-1")
    world.write("c-new")
    assert world.run() == ["c-new"]  # new ones are still processed
    waiting = world.run_item(f"deletion-{BOT}")
    assert (waiting["missing"], waiting["stored"], waiting["confirmed"]) == (2, 5, False)
    assert world.record("c-0")

    assert asyncio.run(collect.confirm_deletes("real", BOT))
    world.run()
    assert world.record("c-0") is None and world.record("c-1") is None
    assert world.run_item(f"deletion-{BOT}") is None
    assert not asyncio.run(collect.confirm_deletes("real", BOT))


def test_source_recovers(world):
    world.write("c-1")
    world.run()
    world.clock.time += timedelta(days=1)
    world.delete("c-1")
    world.run()
    assert world.run_item(f"deletion-{BOT}")
    world.write("c-1", minutes_ago=60 + 24 * 60)
    world.run()
    assert world.run_item(f"deletion-{BOT}") is None
    assert world.status_of("c-1") == "counted"


def test_share_is_counted_for_each_bot(world):
    bots = (BOT, "test-bot")
    for number in range(9):
        world.write(f"c-{number}")
    world.write("t-1", bot="test-bot")
    world.run(bots=bots)
    world.clock.time += timedelta(days=1)
    world.delete("t-1", bot="test-bot")  # 1 of 10 in all, but all of this bot
    world.delete("c-0")
    world.run(bots=bots)
    assert world.record("t-1", bot="test-bot")
    assert world.record("c-0") is None


def test_consent_withdrawn_while_still_writing(world):
    world.write("c-1", consentToContact=True)
    world.run()
    world.write("c-1", "Hi again", minutes_ago=1, status="active", consentToContact=False)
    assert world.run() == []
    assert not world.record("c-1")["may_contact"]
    assert not world.has_transcript("c-1")
    world.clock.time += timedelta(hours=5)
    assert world.run() == ["c-1"]


def test_removed_stays_removed(world):
    world.write("c-1")
    world.run()
    asyncio.run(store.remove_conversation(make_key(BOT, "c-1")))
    world.write("c-1", "Hi again", minutes_ago=1)
    assert world.run() == []
    record = world.record("c-1")
    assert record["status"] == "removed"
    assert record["ended_at"] == (world.clock.time - timedelta(minutes=1)).isoformat()


def test_removed_during_a_run(world):
    world.write("c-1")
    world.run()
    world.write("c-1", "Hi again")
    world.during_analysis = lambda: store.remove_conversation(make_key(BOT, "c-1"))
    assert world.run() == ["c-1"]
    assert world.status_of("c-1") == "removed" and not world.has_transcript("c-1")


def test_changed_during_a_run(world):
    world.write("c-1")

    async def customer_continues():
        await asyncio.to_thread(world.write, "c-1", "Hi again")

    world.during_analysis = customer_continues
    world.run()
    old_hash = world.record("c-1")["hash"]
    assert world.run() == ["c-1"]
    assert world.record("c-1")["hash"] != old_hash


# --- again, and the command line ---


def test_again_keeps_reviews(world):
    for id in ("c-1", "c-2", "c-3"):
        world.write(id)
    world.status["c-3"] = ("held", "personal_data_noticed:name:1")
    world.run()
    world.containers["conversations"].items[make_key(BOT, "c-2"), "record"]["reviewed_by"] = "u1"
    world.clock.time += timedelta(hours=5)

    keys = asyncio.run(collect.list_to_analyze_again(source.BOTS))
    assert keys == [make_key(BOT, "c-1")]
    asyncio.run(collect.analyze_again("real", source.BOTS, keys))
    assert world.status_of("c-1") == "counted"  # the old result still counts
    assert world.run() == ["c-1"]


def test_start_can_not_be_too_old(clock):
    assert collect.read_start("2026-11-01").day == 1
    with pytest.raises(ArgumentTypeError):
        collect.read_start("2026-09-01")


def test_reports_only_after_a_complete_run(world, monkeypatch):
    world.write("c-1")
    monkeypatch.setattr(collect, "COST_LIMIT_USD", 0.0)
    world.run()
    assert world.reports == 0  # stopped at the limit
    world.run()
    assert world.reports == 0  # paused
    asyncio.run(store.delete_pause("real"))
    monkeypatch.setattr(collect, "COST_LIMIT_USD", 1.0)
    world.run()
    assert world.reports == 1
    world.run(scope="test")
    assert world.reports == 1
