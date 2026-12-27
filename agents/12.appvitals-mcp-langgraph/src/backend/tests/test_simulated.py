"""The made-up data, and the six servers. The servers are called without HTTP."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from appvitals import store
from appvitals.config import DATA_DIR
from mcp import Client
from simulated import make_story, servers

FIRST_DAY = datetime(2026, 9, 28, tzinfo=UTC)
DAY = make_story.DAY
TOOLS = {
    "icm": ("search_incidents", "incidents", "incident_id"),
    "slo": ("get_slo_results", "results", "result_id"),
    "ado": ("list_requests", "requests", "id"),
    "s360": ("list_action_items", "items", "item_id"),
    "governance": ("list_alerts", "alerts", "alert_id"),
    "web": ("get_latest_scans", "scans", "property"),
}


@pytest.fixture
def at_day(containers, monkeypatch):
    """A function that sets the time of the servers to a day of the story."""
    monkeypatch.setattr(servers, "problems", {})
    monkeypatch.setattr(servers, "known_start", None)
    first_day = {"id": "start", "scope": "samples", "first_day": FIRST_DAY.date().isoformat()}
    asyncio.run(containers["state"].create_item(first_day))

    def set_day(day, hour=12):
        moment = FIRST_DAY + timedelta(days=day - 1, hours=hour)
        monkeypatch.setattr(servers, "clock", lambda: moment)

    return set_day


async def call(source, **arguments):
    async with Client(servers.SERVERS[source]) as client:
        return await client.call_tool(TOOLS[source][0], arguments)


def read_all(source, **arguments):
    """The records of all pages, and the number of pages."""
    records = []
    pages = 0
    cursor = None
    while cursor or pages == 0:
        result = asyncio.run(call(source, **arguments, cursor=cursor))
        assert not result.is_error
        records += result.structured_content[TOOLS[source][1]]
        cursor = result.structured_content["next_cursor"]
        pages += 1
    return records, pages


def planted():
    return json.loads((DATA_DIR / "_eval" / "planted.json").read_text(encoding="utf-8"))


# --- the story ---


def test_same_story_each_time():
    catalog = make_story.make_catalog()
    story, found = make_story.make_story(catalog)
    assert make_story.as_text(story) == (DATA_DIR / "story" / "story.json").read_text(encoding="utf-8")
    assert found == planted()


def test_nothing_real():
    text = (DATA_DIR / "story" / "story.json").read_text(encoding="utf-8")
    assert "@contoso.example" in text
    assert text.count("@") == text.count("@contoso.example")
    assert text.count("CVE-20") == text.count("CVE-2099")


def test_planted_amounts():
    found = planted()
    assert sum(len(ids) for ids in found["duplicates"].values()) == 20
    assert all(len(ids) == 3 for ids in found["unknown"].values())
    assert len(found["same_cve"]["counts_once"]) == 5
    assert len(found["same_cve"]["counts_twice"]) == 3
    assert len(found["without_date"]) == 8
    assert len(found["instructions"]) == 10
    assert len(found["cve_titles"]) == 6
    assert len(found["emails"]) == 5


# --- what is visible ---


def test_incident_over_time(at_day):
    """Created on day 81 at 00:00, mitigated after 95 minutes, and gone after 30 days."""
    team = ["contoso-checkout-oncall"]
    at_day(80, hour=23)
    assert not [incident for incident in read_all("icm", teams=team)[0] if incident["sev"] == "Sev1"]

    at_day(81, hour=1)
    (incident,) = [incident for incident in read_all("icm", teams=team)[0] if incident["sev"] == "Sev1"]
    assert (incident["state"], incident["mitigated"], incident["root_cause"]) == ("Active", None, None)

    at_day(81, hour=2)
    (incident,) = [incident for incident in read_all("icm", teams=team)[0] if incident["sev"] == "Sev1"]
    assert incident["state"] == "Mitigated"
    assert incident["created"] == "2026-12-17T05:30:00+05:30"
    assert incident["mitigated"] == "2026-12-17T07:05:00+05:30"

    at_day(112)
    assert read_all("icm", teams=team)[0] == []


def test_open_incidents_stay(at_day):
    at_day(115)  # the three unknown ones are older than 30 days, but never end
    open_ones = [incident for incident in read_all("icm")[0] if incident["owning_team"] == "retired-oncall"]
    assert len(open_ones) == 3
    assert read_all("icm", teams=["retired-oncall"], include_open=False)[0] == []


def test_slo_today_grows(at_day):
    slo = ["contoso-checkout-availability"]
    at_day(91, hour=12)
    results = read_all("slo", slo_ids=slo)[0]
    results.sort(key=lambda result: result["day"])
    days = {result["day"] for result in results}
    assert len(days) == 30
    assert results[-1]["day"] == "2026-12-27"
    assert results[-1]["total_requests"] == 50_000
    at_day(91, hour=0)
    assert max(read_all("slo", slo_ids=slo)[0], key=lambda result: result["day"])["total_requests"] == 0


def test_slo_first_day(at_day):
    at_day(1)
    assert len(read_all("slo", slo_ids=["contoso-checkout-availability"])[0]) == 1


def test_area_paths_include_those_below(at_day):
    at_day(91)
    paths = {request["area_path"] for request in read_all("ado", area_paths=["Contoso\\Search"])[0]}
    assert paths == {"Contoso\\Search", "Contoso\\Search\\Backend"}
    assert read_all("ado", area_paths=["Contoso\\Sear"])[0] == []


def test_contoso_on_day_91(at_day):
    """The records from which 78, 88, 59 and 88 follow."""
    at_day(91)
    (incident,) = read_all("icm", teams=["contoso-checkout-oncall"])[0]
    assert incident["sev"] == "Sev1"

    left = []
    for slo_id in ("contoso-checkout-availability", "contoso-checkout-latency"):
        days = {result["day"]: result for result in read_all("slo", slo_ids=[slo_id])[0]}
        total = sum(result["total_requests"] for result in days.values())
        failed = total - sum(result["good_requests"] for result in days.values())
        left.append(100 - 100 * failed / (total * 0.001))
    assert left == pytest.approx([72, 90], abs=1)

    requests = {request["id"]: request for request in read_all("ado", area_paths=["Contoso\\Contoso Checkout"])[0]}
    closed = [request for request in requests.values() if request["closed"]]
    late = [request for request in closed if request["closed"] > request["sla_due"]]
    still_open = [request for request in requests.values() if not request["closed"]]
    assert (len(closed), len(late), len(still_open)) == (20, 2, 1)
    assert still_open[0]["opened"] < "2026-09-28"

    today = "2026-12-27"
    items = {item["item_id"]: item for item in read_all("s360", service_ids=["svc-1001"])[0]}
    overdue = sorted(item["severity"] for item in items.values() if item["due_date"] < today)
    assert overdue == ["High", "Low", "Medium", "Medium"]

    repositories = ["contoso/contoso-checkout-api", "contoso/contoso-checkout-web"]
    alerts = read_all("governance", repositories=repositories)[0]
    states = sorted((alert["severity"], alert["fix_deadline"] < today) for alert in alerts)
    assert states == [("critical", False), ("critical", True), ("high", True), ("medium", False)]

    (scan,) = read_all("web", properties=["contoso-checkout.contoso.example"])[0]
    assert sorted(issue["severity"] for issue in scan["issues"]) == ["High", "Low", "Low", "Low", "Low"]
    assert scan["scan_date"] == today


def test_missing_second_slo_and_website(at_day):
    at_day(84)
    assert read_all("slo", slo_ids=["order-tracking-latency"])[0] == []
    assert read_all("slo", slo_ids=["order-tracking-availability"])[0]
    assert len(read_all("web", properties=["ticket-desk.contoso.example", "help.ticket-desk.contoso.example"])[0]) == 1
    at_day(86)
    assert read_all("slo", slo_ids=["order-tracking-latency"])[0]


def test_applications_without_requests(at_day):
    at_day(91)
    for name in ("Archive Store", "Image Resizer"):
        assert read_all("ado", area_paths=[f"Contoso\\{name}"])[0] == []
    without_date = read_all("ado", area_paths=["Contoso\\Label Printer"])[0]
    assert without_date
    assert all(request["sla_due"] is None for request in without_date)


def test_unknown_severity_for_three_days(at_day):
    seen = []
    for day in range(53, 61):
        at_day(day)
        if any(item["severity"] == "Urgent" for item in read_all("s360")[0]):
            seen.append(day)
    assert seen == planted()["unknown_severity"]["days"]


# --- pages, duplicates and problems ---


def test_pages_and_duplicates(at_day):
    at_day(91)
    found = planted()["duplicates"]
    names = {"icm": "incidents", "ado": "requests", "s360": "actions"}
    for source, name in names.items():
        ids = [str(record[TOOLS[source][2]]) for record in read_all(source)[0]]
        assert sorted(item for item in set(ids) if ids.count(item) == 2) == sorted(found[name])

    results, pages = read_all("slo")
    assert pages == 3
    ids = [result["result_id"] for result in results]
    first_page = ids[: servers.PAGE_SIZE]
    twice = {item for item in ids if ids.count(item) == 2}
    assert len(twice) == 5
    assert any(item in first_page and item in ids[servers.PAGE_SIZE :] for item in twice)


@pytest.mark.parametrize(("source", "day"), [("s360", 40), ("icm", 63)])
def test_empty_day(at_day, source, day):
    at_day(day)
    assert read_all(source)[0] == []
    at_day(day + 1)
    assert read_all(source)[0]


@pytest.mark.parametrize(("source", "day"), [("slo", 52), ("governance", 70), ("governance", 72)])
def test_broken_day(at_day, source, day):
    at_day(day)
    assert asyncio.run(call(source)).is_error


def test_problem_from_the_command_line(at_day, monkeypatch):
    at_day(91)
    assert servers.read_problem("web=empty") == ("web", "empty")
    monkeypatch.setitem(servers.problems, "web", "empty")
    monkeypatch.setitem(servers.problems, "icm", "error")
    assert read_all("web")[0] == []
    assert asyncio.run(call("icm")).is_error
    assert read_all("s360")[0]
    for wrong in ("web", "web=broken", "mail=empty"):
        with pytest.raises(servers.argparse.ArgumentTypeError):
            servers.read_problem(wrong)


def test_all_tools_only_read():
    async def list_tools(source):
        async with Client(servers.SERVERS[source]) as client:
            return (await client.list_tools()).tools

    for source, (name, _, _) in TOOLS.items():
        (tool,) = asyncio.run(list_tools(source))
        assert tool.name == name
        assert tool.annotations.read_only_hint


# --- the start date ---


def test_without_loaded_data_today_is_day_91(containers, clock, monkeypatch):
    monkeypatch.setattr(servers, "known_start", None)
    start = asyncio.run(servers.story_start())
    assert servers.day_of(servers.minutes_since(start, clock.time)) == 91


def test_without_database_today_is_day_91(clock, monkeypatch):
    async def fail():
        raise ConnectionError

    monkeypatch.setattr(servers, "known_start", None)
    monkeypatch.setattr(store, "read_first_day", fail)
    start = asyncio.run(servers.story_start())
    assert servers.day_of(servers.minutes_since(start, clock.time)) == 91


def test_start_date_is_read_once_a_minute(containers, clock, monkeypatch):
    reads = []

    async def count():
        reads.append(1)
        return "2026-09-28"

    monkeypatch.setattr(servers, "known_start", None)
    monkeypatch.setattr(store, "read_first_day", count)
    asyncio.run(servers.story_start())
    asyncio.run(servers.story_start())
    assert len(reads) == 1
    clock.time += timedelta(seconds=61)
    asyncio.run(servers.story_start())
    assert len(reads) == 2
