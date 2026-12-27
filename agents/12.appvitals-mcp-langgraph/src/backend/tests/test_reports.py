"""Writing drafts with a scripted AI, and the review."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import openai
import pytest
from appvitals import reports, store
from appvitals.clients import UnusableAnswer, Usage
from appvitals.facts import read_period
from appvitals.reports import Text, Texts

WEEK = read_period("2026-W52")
MONDAY = datetime(2026, 12, 28, 1, tzinfo=UTC)
KEYS = ("summary", "cause:a", "cause:b")


def refusal():
    response = httpx.Response(400, request=httpx.Request("POST", "https://test.invalid"))
    error = openai.BadRequestError("refused", response=response, body=None)
    error.code = "content_filter"
    return error


def texts(**changes):
    """Right texts for all keys, with some changed. None leaves one out."""
    found = {
        **dict.fromkeys(KEYS, "All is described above."),
        **{f"cause:{key}": text for key, text in changes.items()},
    }
    return Texts(texts=[Text(key=key, text=text) for key, text in found.items() if text is not None])


@pytest.fixture
def model(filled, clock, monkeypatch):
    """A list of answers or errors, used one after the other, then right texts. Remembers the requests."""
    clock.time = MONDAY
    asyncio.run(store.take_lock())
    model = {"answers": [], "requests": []}

    async def ask(client, shape, system, human):
        model["requests"].append(human)
        answer = model["answers"].pop(0) if model["answers"] else texts()
        if isinstance(answer, Exception):
            raise answer
        return answer, Usage(100, 10)

    monkeypatch.setattr(reports, "ask", ask)
    return model


def create(version=1):
    return asyncio.run(reports.create_report(WEEK, "Org", store.now(), version))


def texts_of(report):
    return {text["key"]: text["text"] for text in report["texts"]}


def runs(containers):
    return [item for item in containers["state"].items.values() if item["scope"] == "run"]


# --- the graph ---


def test_right_at_once(model, containers):
    report = create()
    assert len(model["requests"]) == 1
    assert set(texts_of(report)) == set(KEYS)
    assert (report["id"], report["period"], report["status"]) == ("weekly_org_v1", "2026-W52", "draft")
    assert [text["title"] for text in report["texts"]] == ["Summary", "A", "B"]
    [run] = runs(containers)
    assert run["outcome"] == "written"
    assert run["tokens"] == {"input": 100, "output": 10}


def test_wrong_text_is_written_once_more(model):
    model["answers"] = [texts(a="It fell to 12345."), Texts(texts=[Text(key="cause:a", text="Better.")])]
    report = create()
    assert texts_of(report)["cause:a"] == "Better."
    second = model["requests"][1]
    assert "TEXT cause:a" in second
    assert "TEXT summary" not in second
    assert "YOUR LAST DRAFT: It fell to 12345." in second
    assert "The number 12345 is not in the facts." in second


def test_wrong_twice_is_left_out(model):
    model["answers"] = [texts(a="12345"), texts(a="54321", b="Unasked 777")]
    report = create()
    assert texts_of(report)["cause:a"] is None
    assert texts_of(report)["cause:b"] == "All is described above."  # an answer that nobody asked for is ignored
    assert len(model["requests"]) == 2


def test_missing_text_is_wrong(model):
    model["answers"] = [texts(b=None)]
    assert texts_of(create())["cause:b"] == "All is described above."
    assert len(model["requests"]) == 2


def test_number_of_another_application(model):
    """91 belongs to "a", not to "b"."""
    value = 0

    async def find():
        return (await store.latest_result("a", "2026-12-27"))["overall"]["value"]

    value = asyncio.run(find())
    model["answers"] = [texts(b=f"It is {value}."), texts(b=f"It is {value}.")]
    assert texts_of(create())["cause:b"] is None


def test_refused_once(model):
    model["answers"] = [refusal()]
    report = create()
    assert None not in texts_of(report).values()
    assert "<titles>" in model["requests"][0]
    assert "<titles>" not in model["requests"][1]


def test_refused_twice(model):
    model["answers"] = [refusal(), refusal()]
    report = create()
    assert set(texts_of(report).values()) == {None}
    assert len(model["requests"]) == 2


def test_refused_while_correcting(model):
    model["answers"] = [texts(a="12345"), refusal(), refusal()]
    found = texts_of(create())
    assert found["cause:a"] is None
    assert found["summary"] == "All is described above."


def test_unusable_answers(model):
    model["answers"] = [UnusableAnswer(Usage(5, 5)), UnusableAnswer(Usage(5, 5))]
    assert set(texts_of(create()).values()) == {None}
    assert len(model["requests"]) == 2


# --- failures ---


def test_model_down_three_times(model, containers, clock):
    model["answers"] = [ConnectionError(), ConnectionError(), ConnectionError()]
    assert create() is None
    attempt = asyncio.run(store.read_attempt("2026-W52", "weekly_org"))
    assert attempt["attempts"] == 1
    assert attempt["next_try_at"] == (MONDAY + timedelta(hours=1)).isoformat()
    assert create() is None
    report = create()
    assert set(texts_of(report).values()) == {None}
    assert report["facts"]["attention"] == ["a", "b"]  # the figures get out in any case


def test_no_data(model, containers):
    containers["snapshots"].partitions.clear()
    assert create() is None
    assert runs(containers)[0]["outcome"] == "no data"
    assert model["requests"] == []


def test_lock_lost_while_writing(model, containers, clock, monkeypatch):
    async def ask(*_):
        clock.time += timedelta(minutes=6)
        return texts(), Usage()

    monkeypatch.setattr(reports, "ask", ask)
    with pytest.raises(store.NoLock):
        create()
    assert containers["reports"].items == {}


def test_existing_report_stays(model, containers):
    create()
    containers["reports"].items["2026-W52", "weekly_org_v1"]["status"] = "approved"
    create()
    assert containers["reports"].items["2026-W52", "weekly_org_v1"]["status"] == "approved"


# --- which reports are missing ---


def ids(kind, existing, now):
    return [period.id for period in reports.due_periods(kind, existing, now)]


def test_due_periods():
    assert ids("weekly", [], MONDAY - timedelta(seconds=1)) == ["2026-W51"]
    assert ids("weekly", [], MONDAY) == ["2026-W52"]
    assert ids("weekly", ["2026-W50", "2026-W49"], MONDAY) == ["2026-W50", "2026-W51", "2026-W52"]
    assert ids("weekly", ["2026-W53"], MONDAY) == []
    assert ids("weekly", ["2026-W52"], datetime(2027, 1, 12, tzinfo=UTC)) == ["2026-W52", "2026-W53", "2027-W01"]
    assert ids("monthly", ["2026-11"], datetime(2027, 1, 1, 1, tzinfo=UTC)) == ["2026-11", "2026-12"]
    assert ids("monthly", ["2026-11"], datetime(2027, 1, 1, 0, 59, tzinfo=UTC)) == ["2026-11"]


def test_names():
    assert reports.name_of("weekly", "Data & Platform") == "weekly_data-platform"
    assert reports.report_names("monthly") == {"monthly_all": None}


@pytest.fixture
def created(two_apps, monkeypatch):
    """Two organizations, and a list of the reports that would be written."""
    two_apps["b"].organization = "Two"
    created = []

    async def create_report(period, organization, now):
        created.append((period.id, organization))

    monkeypatch.setattr(reports, "create_report", create_report)
    return created


def test_stopped_between_two_organizations(created, clock):
    report = {"id": "weekly_org_v1", "period": "2026-W52", "kind": "weekly"}
    asyncio.run(store.create_report(report))
    asyncio.run(reports.write_due_reports(MONDAY))
    assert created == [("2026-W52", "Two"), ("2026-11", None)]


def test_waits_after_a_failure(created, clock):
    async def run():
        await store.take_lock()
        await store.save_attempt("2026-W52", "weekly_org", 1, MONDAY + timedelta(hours=1))
        await reports.write_due_reports(MONDAY)
        first = list(created)
        await reports.write_due_reports(MONDAY + timedelta(hours=1))
        return first

    assert ("2026-W52", "Org") not in asyncio.run(run())
    assert ("2026-W52", "Org") in created


# --- review ---


@pytest.fixture
def draft(model):
    create()
    return read


def read(version=1):
    return asyncio.run(store.read_report("2026-W52", f"weekly_org_v{version}"))


def change(action, report, *values):
    return asyncio.run(action(report, report["_etag"], *values))


def test_save_texts(draft):
    change(reports.save_texts, draft(), {"summary": " New. ", "cause:a": ""})
    found = texts_of(draft())
    assert (found["summary"], found["cause:a"], found["cause:b"]) == ("New.", None, "All is described above.")


@pytest.mark.parametrize("text", ["There were 12345 incidents.", "Fix CVE-2099-10001", "See https://x.example"])
def test_wrong_text_of_a_reviewer(draft, text):
    with pytest.raises(reports.WrongText) as error:
        change(reports.save_texts, draft(), {"summary": "Fine.", "cause:a": text})
    assert error.value.title == "A"
    assert texts_of(draft())["summary"] == "All is described above."  # nothing is saved


def test_whole_review(draft):
    change(reports.approve, draft())
    assert draft()["status"] == "approved"
    for action, values in ((reports.approve, ()), (reports.save_texts, ({},))):
        with pytest.raises(reports.WrongStatus):
            change(action, draft(), *values)

    change(reports.withdraw, draft(), "Wrong, says a@b.example about CVE-2099-10001")
    assert draft()["status"] == "withdrawn"
    assert draft()["withdrawn_reason"] == "Wrong, says [email] about [hidden]"

    asyncio.run(reports.correct(draft()))
    new = draft(2)
    assert (new["status"], new["version"], new["withdrawn_reason"]) == ("draft", 2, None)
    assert new["facts"] == draft()["facts"]
    with pytest.raises(reports.ReportChanged):  # there is a newer version already
        asyncio.run(reports.correct(draft()))


def test_wrong_status(draft):
    for action in (lambda report: reports.withdraw(report, "x", "reason"), reports.correct):
        with pytest.raises(reports.WrongStatus) as error:
            asyncio.run(action(draft()))
        assert error.value.status == "draft"


def test_old_etag(draft):
    old = draft()
    change(reports.save_texts, old, {"summary": "First."})
    for action, values in ((reports.save_texts, ({"summary": "Second."},)), (reports.approve, ())):
        with pytest.raises(reports.ReportChanged):
            change(action, old, *values)
    assert texts_of(draft())["summary"] == "First."


# --- recreating ---


def recreate(period="2026-W52", name="weekly_org"):
    return asyncio.run(reports.recreate(period, name))


def test_recreate(draft):
    assert recreate() == "Written as version 2."
    assert (draft()["status"], draft(2)["status"]) == ("replaced", "draft")
    change(reports.approve, draft(2))
    assert recreate() == "Withdraw the approved version first."


def test_recreate_refuses(draft, containers, monkeypatch):
    assert recreate(name="weekly_none") == "There is no such report."
    assert recreate(period="2026-12") == "The period doesn't fit the report."
    containers["snapshots"].partitions.clear()
    assert recreate().startswith("It couldn't be written.")
    assert draft()["status"] == "draft"
