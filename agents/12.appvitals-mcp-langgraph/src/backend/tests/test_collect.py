"""Collecting, deciding and refreshing, with sources that answer what the test tells them."""

import asyncio
from collections import defaultdict
from datetime import timedelta
from typing import Any

import pytest
from appvitals import collect, plans, store
from appvitals.catalog import App
from mcp.server import MCPServer
from pydantic import BaseModel

APP_IDS = ("a", "b", "c", "d")


@pytest.fixture
def world(containers, clock, monkeypatch):
    """Four applications, a free lock, and sources whose records are in a dictionary."""
    apps = {}
    for app_id in APP_IDS:
        source_ids = {
            "icm": [f"{app_id}-team"],
            "slo": [f"{app_id}-slo1", f"{app_id}-slo2"],
            "ado": [f"Org\\{app_id}"],
            "s360": [f"{app_id}-service"],
            "governance": [f"{app_id}/api", f"{app_id}/web"],
            "web": None if app_id == "d" else [f"{app_id}.example"],
        }
        apps[app_id] = App(app_id, app_id.upper(), "Org", "Team", 1, source_ids)
    monkeypatch.setattr(collect, "get_apps", lambda: apps)
    monkeypatch.setattr(collect, "source_locks", defaultdict(asyncio.Lock))
    monkeypatch.setattr(collect, "refreshing", set())
    asyncio.run(store.take_lock())

    answers = {}  # source -> records, or an exception

    async def read_all(plan, ids=None):
        answer = answers.get(plan.source, [])
        if isinstance(answer, Exception):
            raise answer
        if ids:
            return [record for record in answer if record[plan.catalog_id_from] in ids]
        return answer

    monkeypatch.setattr(collect, "read_all", read_all)
    monkeypatch.setattr(collect.read_with_attempts, "__defaults__", (None, (0, 0)))  # no waiting
    return answers


PLANS = plans.load_plans()


def incident(app_id, number=1, **changes):
    record = {
        "incident_id": number,
        "owning_team": f"{app_id}-team",
        "sev": "Sev2",
        "title": "Slow",
        "root_cause": None,
        "created": "2026-12-20T05:30:00+05:30",
        "mitigated": None,
        "contact_name": "Mirela Tornqvist",
    }
    return {**record, **changes}


def alert(app_id, number, cve, repository="api", **changes):
    record = {
        "alert_id": f"GA-{number}",
        "repository": f"{app_id}/{repository}",
        "tool": "Dependabot",
        "cve": cve,
        "title": "Outdated",
        "severity": "critical",
        "fix_deadline": "2026-12-30",
    }
    return {**record, **changes}


def slo_result(slo_id, day="2026-12-27", good=99):
    return {
        "result_id": f"{slo_id}_{day}",
        "slo_id": slo_id,
        "name": "Availability",
        "target": "99.9%",
        "day": day,
        "good_requests": good,
        "total_requests": 100,
    }


def scan(app_id, issues):
    found = []
    for number in range(issues):
        issue = {
            "issue_id": f"W-{number}",
            "type": "privacy",
            "severity": "Low",
            "title": "x",
            "first_seen": "2026-12-01",
        }
        found.append(issue)
    return {"property": f"{app_id}.example", "scan_date": "2026-12-27", "issues": found}


def run(source="icm"):
    """One collection now."""
    return asyncio.run(collect.collect_source(PLANS[source], store.now(), waits=(0, 0)))


def state_of(source="icm"):
    return asyncio.run(store.read_source_state(source))


def latest(app_id, source="icm"):
    return asyncio.run(store.latest_snapshot(app_id, source, store.now()))


def snapshots(containers, status):
    return [item for item in containers["snapshots"].items.values() if item["status"] == status]


# --- reading from a server ---


class Answer(BaseModel):
    incidents: Any = None
    next_cursor: str | None = None


def read_from(*pages, wait=0):
    """Read from a real MCP server in this process. Each page is an answer, or an exception."""
    server = MCPServer("test")

    @server.tool()
    async def search_incidents(
        created_within_days: int, include_open: bool, teams: list[str] | None = None, cursor: str = "0"
    ) -> Answer:
        await asyncio.sleep(wait)
        page = pages[int(cursor) % len(pages)]
        if isinstance(page, Exception):
            raise page
        return page

    plan = PLANS["icm"].model_copy(update={"server": server})
    return collect.read_all(plan)


def test_pages():
    first = Answer(incidents=[{"n": 1}, {"n": 2}], next_cursor="1")
    second = Answer(incidents=[{"n": 3}])
    assert asyncio.run(read_from(first, second)) == [{"n": 1}, {"n": 2}, {"n": 3}]


@pytest.mark.parametrize(
    ("pages", "reason"),
    [
        ([RuntimeError("secret")], "The source reported an error"),
        ([Answer(incidents=[{}], next_cursor="1"), RuntimeError("secret")], "The source reported an error"),
        ([Answer()], "The answer has an unknown structure"),
        ([Answer(incidents="none")], "The answer has an unknown structure"),
        ([Answer(incidents=["text"])], "The answer has an unknown structure"),
        ([Answer(incidents=[], next_cursor="0")], "The answer has too many pages"),
    ],
)
def test_unusable_answer(pages, reason):
    with pytest.raises(collect.SourceError) as caught:
        asyncio.run(read_from(*pages))
    assert str(caught.value) == reason


def test_server_down():
    plan = PLANS["icm"].model_copy(update={"server": "http://127.0.0.1:9/mcp"})
    with pytest.raises(collect.SourceError, match="The source can't be reached"):
        asyncio.run(collect.read_all(plan))


def test_time_limit_reaches_the_caller():
    async def read():
        async with asyncio.timeout(0.2):
            await read_from(Answer(incidents=[]), wait=5)

    with pytest.raises(TimeoutError):
        asyncio.run(read())


# --- failures of a source ---


def test_three_attempts(world, containers, monkeypatch):
    attempts = []

    async def fail(plan, ids=None):
        attempts.append(1)
        raise collect.SourceError("The source can't be reached")

    monkeypatch.setattr(collect, "read_all", fail)
    assert run() == []
    state = state_of()
    assert len(attempts) == 3
    assert state["failure"]["reason"] == "The source can't be reached"
    assert state["next_try_at"] == (store.now() + timedelta(minutes=15)).isoformat()
    assert state["completed_at"] is None
    (log,) = [item for item in containers["state"].items.values() if item["scope"] == "run"]
    assert log["outcome"] == "failed"


def test_second_attempt_works(world, monkeypatch):
    attempts = []

    async def fail_once(plan, ids=None):
        attempts.append(1)
        if len(attempts) == 1:
            raise collect.SourceError("The source can't be reached")
        return [incident("a")]

    monkeypatch.setattr(collect, "read_all", fail_once)
    assert run() == list(APP_IDS)
    assert state_of()["failure"] is None


def test_too_slow(world, monkeypatch):
    async def sleep(plan, ids=None):
        await asyncio.sleep(5)

    monkeypatch.setattr(collect, "read_all", sleep)
    monkeypatch.setattr(collect, "COLLECT_SECONDS", 0.05)
    run()
    assert state_of()["failure"]["reason"] == "The source didn't answer in time"


def test_failure_keeps_old_data_and_ends(world, clock):
    world["icm"] = [incident("a")]
    run()
    clock.time += timedelta(minutes=1)
    world["icm"] = collect.SourceError("The source reported an error")
    run()
    assert latest("a")["count"] == 1
    asyncio.run(store.take_lock())
    clock.time += timedelta(minutes=1)
    world["icm"] = [incident("a")]
    run()
    assert (state_of()["failure"], state_of()["next_try_at"]) == (None, None)


def test_not_approved(world, containers, monkeypatch):
    monkeypatch.setattr(collect, "is_approved", lambda source: False)
    world["icm"] = [incident("a")]
    assert run() == []
    assert state_of()["failure"]["reason"] == "Plan not approved"
    assert containers["snapshots"].items == {}
    writes = containers["state"].writes
    run()  # a minute later
    assert containers["state"].writes == writes


def test_without_the_lock(world, containers):
    asyncio.run(store.release_lock())
    with pytest.raises(store.NoLock):
        run()
    assert containers["snapshots"].items == {}


# --- records ---


def test_what_is_saved(world, containers):
    world["icm"] = [incident("a", title="Ask jo@b.example", mitigated="2026-12-20T07:00:00+05:30")]
    assert run() == list(APP_IDS)
    saved = latest("a")
    assert saved["records"] == [
        {
            "id": "1",
            "severity": 2,
            "title": "Ask [email]",
            "cause": None,
            "created_at": "2026-12-20T00:00:00+00:00",
            "mitigated_at": "2026-12-20T01:30:00+00:00",
            "catalog_id": "a-team",
        }
    ]
    assert "contact_name" not in saved["received"][0]
    assert saved["received"][0]["title"] == "Ask [email]"
    assert latest("b")["records"] == []  # no incidents is a good result
    assert "Mirela" not in str(containers["snapshots"].items)


def test_duplicates_keep_the_last(world):
    world["icm"] = [incident("a", 1, title="Old"), incident("a", 2), incident("a", 1, title="New")]
    run()
    assert [record["title"] for record in latest("a")["records"]] == ["New", "Slow"]


def test_duplicate_vulnerabilities(world):
    cve = "CVE-2099-10001"
    world["governance"] = [
        alert("a", 1, cve),
        alert("a", 2, cve),  # the same one in the same repository
        alert("a", 3, cve, repository="web"),  # must be fixed twice
        alert("a", 4, None),
        alert("a", 5, None),
    ]
    run("governance")
    assert [record["id"] for record in latest("a", "governance")["records"]] == ["GA-2", "GA-3", "GA-4", "GA-5"]


def test_another_order_is_no_change(world, clock):
    world["icm"] = [incident("a", 1), incident("a", 2)]
    run()
    clock.time += timedelta(minutes=1)
    world["icm"] = [incident("a", 2), incident("a", 1)]
    assert run() == []


def test_paths(world):
    request = {"id": 5, "title": "Quota", "opened": "2026-12-01T00:00:00Z", "closed": None, "sla_due": None}
    world["ado"] = [{**request, "area_path": "Org\\a\\Backend"}, {**request, "area_path": "Org\\ab"}]
    run("ado")
    assert latest("a", "ado")["count"] == 1
    assert state_of("ado")["incomplete"] == [{"app_id": "a", "record": "5", "field": "sla_at"}]


def test_unknown_records(world, containers):
    nobody = incident("x", 7, title="Ask jo@b.example")
    without_team = incident("a", 8, owning_team=None)
    world["icm"] = [incident("a"), nobody, without_team]
    run()
    unknown = containers["state"].items["unknown", "icm"]
    assert unknown["count"] == 2
    assert [record["incident_id"] for record in unknown["records"]] == [7, 8]
    assert "contact_name" not in unknown["records"][0]
    assert unknown["records"][0]["title"] == "Ask [email]"


def test_wrong_record_in_one_application(world, clock):
    world["icm"] = [incident("a"), incident("b")]
    run()
    clock.time += timedelta(minutes=1)
    world["icm"] = [incident("a", sev="Urgent"), incident("b", title="Changed")]
    assert run() == ["b"]
    state = state_of()
    assert state["errors"] == [{"app_id": "a", "record": "1", "field": "severity"}]
    assert latest("a")["records"][0]["severity"] == 2
    assert state["apps"]["a"]["read_at"] < state["apps"]["b"]["read_at"]  # a becomes stale by itself

    clock.time += timedelta(minutes=1)
    world["icm"] = [incident("a", sev="Sev1"), incident("b", title="Changed")]
    assert run() == ["a"]
    assert state_of()["errors"] == []


@pytest.mark.parametrize("field", ["incident_id", "title", "created"])
@pytest.mark.parametrize("value", [None, "", "  "])
def test_missing_field(world, field, value):
    world["icm"] = [incident("a", **{field: value})]
    run()
    assert len(state_of()["errors"]) == 1
    assert latest("a") is None


def test_missing_second_slo(world, clock):
    both = [slo_result("a-slo1"), slo_result("a-slo2")]
    world["slo"] = both
    run("slo")
    read_at = state_of("slo")["apps"]["a"]["read_at"]
    clock.time += timedelta(minutes=1)
    world["slo"] = [slo_result("a-slo1", good=1)]
    assert run("slo") == []
    state = state_of("slo")
    assert {"app_id": "a", "catalog_id": "a-slo2"} in state["missing"]
    assert state["apps"]["a"]["read_at"] == read_at  # counts as not read
    assert len(latest("a", "slo")["records"]) == 2


def test_scan_without_issues_is_not_a_missing_scan(world):
    world["web"] = [scan("a", 0)]
    run("web")
    assert latest("a", "web")["count"] == 0
    assert latest("b", "web") is None
    missing = [entry["app_id"] for entry in state_of("web")["missing"]]
    assert missing == ["b", "c"]  # the source doesn't apply to d


def test_issues_without_duplicates(world):
    twice = scan("a", 2)
    twice["issues"] += twice["issues"]
    world["web"] = [twice]
    run("web")
    assert latest("a", "web")["count"] == 2


def test_scan_without_a_list(world):
    world["web"] = [{**scan("a", 0), "issues": None}]
    run("web")
    assert state_of("web")["errors"] == [{"app_id": "a", "record": "a.example", "field": "issues"}]


def test_only_critical_and_high_need_a_deadline(world):
    world["governance"] = [
        alert("a", 1, None, fix_deadline=None),
        alert("a", 2, None, fix_deadline=None, severity="high"),
        alert("a", 3, None, fix_deadline=None, severity="low"),
    ]
    run("governance")
    assert [entry["record"] for entry in state_of("governance")["incomplete"]] == ["GA-1", "GA-2"]


# --- new or unchanged ---


def test_unchanged(world, containers, clock):
    world["icm"] = [incident("a")]
    assert run() == list(APP_IDS)
    clock.time += timedelta(minutes=5)
    asyncio.run(store.take_lock())
    assert run() == []
    assert len(snapshots(containers, "used")) == 4  # nothing new on the same day
    assert state_of()["apps"]["a"]["read_at"] == store.now().isoformat()

    clock.time += timedelta(days=1)
    asyncio.run(store.take_lock())
    assert run() == []
    assert len(snapshots(containers, "used")) == 8  # the first one of each day is always saved


def test_stop_before_the_state_is_saved(world, containers, clock, monkeypatch):
    world["icm"] = [incident("a")]
    save = store.save_source_state

    async def stop(state):
        raise ConnectionError

    monkeypatch.setattr(store, "save_source_state", stop)
    with pytest.raises(ConnectionError):
        run()
    monkeypatch.setattr(store, "save_source_state", save)
    assert state_of()["completed_at"] is None  # still due
    clock.time += timedelta(minutes=1)
    assert run() == list(APP_IDS)
    assert latest("a")["count"] == 1


# --- suspicious data ---


def fill(world, clock):
    """All four applications have an incident. Then a minute passes."""
    world["icm"] = [incident(app_id) for app_id in APP_IDS]
    run()
    clock.time += timedelta(minutes=1)


def test_exactly_half_is_normal(world, clock):
    fill(world, clock)
    world["icm"] = [incident("a"), incident("b")]
    assert run() == ["c", "d"]
    assert state_of()["waiting"] is None


def test_more_than_half_waits(world, containers, clock):
    fill(world, clock)
    world["icm"] = [incident("a", title="Changed")]
    assert run() == []
    state = state_of()
    assert (state["waiting"]["had"], state["waiting"]["empty"]) == (4, 3)
    assert state["completed_at"] == store.now().isoformat()
    assert state["apps"]["a"]["read_at"] < store.now().isoformat()
    assert latest("a")["records"][0]["title"] == "Slow"
    assert len(snapshots(containers, "waiting")) == 4


def test_first_collection_is_never_suspicious(world):
    world["icm"] = []
    assert run() == list(APP_IDS)


def test_scans_without_issues(world, clock):
    world["web"] = [scan("a", 2), scan("b", 1), scan("c", 0)]
    run("web")
    clock.time += timedelta(minutes=1)
    world["web"] = [scan("a", 0), scan("b", 0), scan("c", 0)]
    run("web")
    assert state_of("web")["waiting"]["had"] == 2  # only issues count


def wait_for_decision(world, clock):
    fill(world, clock)
    world["icm"] = []
    run()
    clock.time += timedelta(minutes=1)
    return state_of()["waiting"]["collection"]


def decide(collection, accept):
    return asyncio.run(collect.decide("icm", collection, accept, store.now()))


def test_accept(world, containers, clock):
    collection = wait_for_decision(world, clock)
    before = store.now() - timedelta(seconds=1)
    assert sorted(decide(collection, accept=True)) == list(APP_IDS)
    assert latest("a")["records"] == []
    assert asyncio.run(store.latest_snapshot("a", "icm", before))["count"] == 1  # the past stays as it was
    state = state_of()
    assert (state["waiting"], state["rejected"], state["apps"]["a"]["count"]) == (None, False, 0)
    assert state["apps"]["a"]["read_at"] == (store.now() - timedelta(minutes=1)).isoformat()


def test_reject_then_normal(world, containers, clock):
    collection = wait_for_decision(world, clock)
    assert decide(collection, accept=False) == []
    assert state_of()["rejected"]
    assert latest("a")["count"] == 1
    assert len(snapshots(containers, "rejected")) == 4
    run()  # empty again, so it waits again
    assert state_of()["waiting"]
    assert state_of()["rejected"]

    clock.time += timedelta(minutes=1)
    world["icm"] = [incident(app_id) for app_id in APP_IDS]
    run()
    assert not state_of()["rejected"]


def test_decide_twice(world, clock):
    collection = wait_for_decision(world, clock)
    decide(collection, accept=False)
    with pytest.raises(collect.Changed):
        decide(collection, accept=True)


def test_decide_too_late(world, containers, clock):
    old = wait_for_decision(world, clock)
    run()  # suspicious too: replaces the waiting data
    assert state_of()["waiting"]["collection"] != old
    assert len(snapshots(containers, "dropped")) == 4
    with pytest.raises(collect.Changed):
        decide(old, accept=True)


def test_normal_data_replaces_waiting_data(world, containers, clock):
    collection = wait_for_decision(world, clock)
    world["icm"] = [incident(app_id, title="New") for app_id in APP_IDS]
    assert run() == list(APP_IDS)
    assert state_of()["waiting"] is None
    assert snapshots(containers, "waiting") == []
    assert latest("a")["records"][0]["title"] == "New"
    with pytest.raises(collect.Changed):
        decide(collection, accept=True)


def test_decision_that_stopped_halfway(world, containers, clock, monkeypatch):
    collection = wait_for_decision(world, clock)
    save = store.save_snapshot
    saved = []

    async def stop_after_two(snapshot):
        if len(saved) == 2:
            raise ConnectionError
        saved.append(1)
        await save(snapshot)

    monkeypatch.setattr(store, "save_snapshot", stop_after_two)
    with pytest.raises(ConnectionError):
        decide(collection, accept=True)
    monkeypatch.setattr(store, "save_snapshot", save)
    decide(collection, accept=True)
    assert snapshots(containers, "waiting") == []
    assert all(latest(app_id)["count"] == 0 for app_id in APP_IDS)


# --- refreshing ---


def refresh(app_id="a"):
    return asyncio.run(collect.refresh_app(app_id, store.now()))


def fill_all(world, clock):
    world["icm"] = [incident("a")]
    world["slo"] = [slo_result("a-slo1"), slo_result("a-slo2")]
    world["web"] = [scan("a", 1)]
    for source in ("icm", "slo", "web"):
        run(source)
    clock.time += timedelta(minutes=1)


def test_refresh(world, clock):
    fill_all(world, clock)
    world["icm"] = [incident("a", title="New")]
    assert refresh() == dict.fromkeys(("icm", "slo", "ado", "s360", "governance", "web"), "done")
    assert latest("a")["records"][0]["title"] == "New"
    assert "web" not in refresh("d")


def test_refresh_that_finds_nothing(world, clock):
    fill_all(world, clock)
    world["icm"] = []
    assert refresh()["icm"] == "checking"
    assert state_of()["forced"]
    assert latest("a")["count"] == 1
    run()
    assert not state_of()["forced"]


def test_refresh_fails(world, clock, monkeypatch):
    fill_all(world, clock)
    world["icm"] = collect.SourceError("The source reported an error")
    world["slo"] = [slo_result("a-slo1")]  # the second one is missing
    world["governance"] = [alert("a", 1, None, severity="Urgent")]
    monkeypatch.setattr(collect, "is_approved", lambda source: source != "s360")
    outcomes = refresh()
    assert outcomes == {
        "icm": "failed",
        "slo": "failed",
        "ado": "done",
        "s360": "failed",
        "governance": "failed",
        "web": "done",
    }


def test_refresh_too_slow(world, monkeypatch):
    async def sleep(plan, ids=None):
        await asyncio.sleep(5)

    monkeypatch.setattr(collect, "read_all", sleep)
    monkeypatch.setattr(collect, "REFRESH_SECONDS", 0.05)
    assert set(refresh().values()) == {"failed"}


def test_refresh_while_data_waits(world, clock):
    wait_for_decision(world, clock)
    assert refresh()["icm"] == "waiting"


def test_refresh_during_a_collection(world):
    async def both():
        async with collect.source_locks["icm"]:
            return await collect.refresh_app("a", store.now())

    outcomes = asyncio.run(both())
    assert (outcomes["icm"], outcomes["ado"]) == ("busy", "done")


def test_double_click(world):
    async def twice():
        return await asyncio.gather(
            collect.refresh_app("a", store.now()), collect.refresh_app("a", store.now()), return_exceptions=True
        )

    first, second = asyncio.run(twice())
    assert first["icm"] == "done"
    assert isinstance(second, collect.AlreadyRefreshing)
    assert refresh()["icm"] == "done"  # afterwards it works again


def test_refresh_without_the_lock(world):
    asyncio.run(store.release_lock())
    with pytest.raises(store.NoLock):
        refresh()
    assert collect.refreshing == set()
