"""What each page shows, for both roles."""

import asyncio
import json
from datetime import timedelta

import pytest
from appvitals import scoring, store, views

ROLES = ("everyone", "security")


def open_view(name, clock, role="everyone"):
    return asyncio.run(getattr(views, name)(role, clock.time))


def open_app(apps, clock, role="everyone", app_id="a"):
    return asyncio.run(views.application(apps[app_id], role, clock.time))


def source_of(shown, name):
    return next(source for source in shown["sources"] if source["name"] == name)


# --- roles ---


def test_for_role_hides_details_at_any_depth():
    value = {
        "parts": [{"lost": [{"source": "governance", "records": ["GA-1"]}, {"source": "s360", "records": ["S1"]}]}],
        "titles": [["Patch CVE-2099-10001"]],
    }
    shown = views.for_role(value, "everyone")
    assert [line["records"] for line in shown["parts"][0]["lost"]] == [[], ["S1"]]
    assert shown["titles"] == [["Patch [hidden]"]]
    assert value["titles"] == [["Patch CVE-2099-10001"]]  # the original is unchanged
    assert views.for_role(value, "security") == value


def test_no_view_shows_vulnerabilities_to_everyone(filled, clock):
    async def open_all():
        shown = [await views.application(app, "everyone", clock.time) for app in filled.values()]
        for name in ("portfolio", "reliability", "compliance", "changes", "quality"):
            shown.append(await getattr(views, name)("everyone", clock.time))
        shown.append(await views.record(filled["a"], "icm", "7", "everyone"))
        return shown

    text = json.dumps(asyncio.run(open_all()))
    for detail in ("GA-1", "a-secret-repo", "Hole in parser", "10001", "10002"):
        assert detail not in text


@pytest.mark.parametrize("first", ROLES)
def test_cache_does_not_mix_roles(filled, clock, first):
    second = ROLES[1 - ROLES.index(first)]
    shown = {role: open_view("compliance", clock, role) for role in (first, second)}
    assert shown["everyone"]["vulnerabilities"] == {"count": 1, "hidden": True, "items": []}
    assert shown["security"]["vulnerabilities"]["items"][0]["cve"] == "CVE-2099-10001"


# --- cache ---


def test_cache_is_used_and_cleared(filled, clock, monkeypatch):
    loads = []

    async def load():
        loads.append(1)
        return len(loads)

    async def run():
        first = await views.cached("x", load)
        again = await views.cached("x", load)
        views.clear_cache()
        cleared = await views.cached("x", load)
        monkeypatch.setattr(views, "CACHE_SECONDS", 0)
        old = await views.cached("x", load)
        return [first, again, cleared, old]

    assert asyncio.run(run()) == [1, 1, 2, 3]


def test_data_that_changed_while_loading_is_not_kept(clock):
    async def run():
        async def load():
            views.clear_cache()  # new data arrives now
            return "old"

        await views.cached("x", load)
        return "x" in views.cache

    assert asyncio.run(run()) is False


# --- portfolio ---


def test_portfolio_worst_first(filled, clock):
    apps = open_view("portfolio", clock)["apps"]
    assert [app["id"] for app in apps] == ["a", "b"]
    first = apps[0]
    assert first["date"] == "2026-12-27"
    assert first["compared_with"] == "2026-12-20"
    overall = first["scores"]["overall"]
    assert overall["change"] == overall["value"] - 100
    assert apps[1]["scores"]["web"]["state"] == "not_applicable"
    assert apps[1]["scores"]["web"]["change"] is None


def test_portfolio_without_data_is_last(filled, clock, containers):
    del containers["scores"].items["a", "2026-12-20"]
    del containers["scores"].items["a", "2026-12-27"]
    containers["scores"].partitions["a"].clear()
    apps = open_view("portfolio", clock)["apps"]
    assert [app["id"] for app in apps] == ["b", "a"]
    assert apps[1]["scores"] is None
    assert apps[1]["color"] is None


def test_change_over_new_rules(filled, clock, containers):
    containers["scores"].items["a", "2026-12-20"]["rules_version"] = 0
    apps = open_view("portfolio", clock)["apps"]
    assert apps[0]["scores"]["overall"]["change"] == "not_comparable"
    assert open_view("changes", clock)["apps"] == []


def test_seven_days_ago_can_be_earlier(filled, clock):
    """The latest result up to that day counts, and the answer names its date."""
    clock.time += timedelta(days=3)
    asyncio.run(store.take_lock())
    asyncio.run(scoring.update_results(["a"], clock.time))
    app = open_view("portfolio", clock)["apps"][0]
    assert (app["date"], app["compared_with"]) == ("2026-12-30", "2026-12-20")


# --- lists ---


def test_reliability(filled, clock):
    app = open_view("reliability", clock)["apps"][0]
    assert app["incidents"]["sev1"] == 1
    assert app["incidents"]["open"] == 1
    assert app["slos"] == []


def test_changes_with_causes(filled, clock):
    apps = open_view("changes", clock)["apps"]
    assert [app["id"] for app in apps] == ["a"]  # nothing has changed for b
    security = next(score for score in apps[0]["scores"] if score["name"] == "security")
    assert security["old"] == 100
    assert {cause["rule"] for cause in security["causes"]} == {"action_high", "critical_overdue"}


def test_changes_shows_ten(filled, clock, monkeypatch):
    monkeypatch.setattr(views, "MOST_CHANGED", 0)
    assert open_view("changes", clock)["apps"] == []


def test_compliance(filled, clock):
    shown = open_view("compliance", clock)
    assert [(item["record"], item["status"]) for item in shown["actions"]] == [("S1", "overdue"), ("S2", "due_soon")]
    assert [(item["record"], item["age_days"]) for item in shown["web"]] == [("a.example/shop", 7)]
    assert shown["vulnerability_counts"]["a"]["critical"] == 1


def test_due_soon_ends_after_seven_days(clock):
    due = [clock.time, clock.time + timedelta(days=7), clock.time + timedelta(days=7, seconds=1)]
    records = [{"id": "1", "title": "x", "severity": "low", "due_at": moment.isoformat()} for moment in due]
    found = views.open_items("action_item", records, clock.time)
    assert [item["status"] for item in found] == ["overdue", "due_soon", "later"]


def test_open_items_of_an_unknown_kind(clock):
    found = views.open_items("other", [{"id": "1", "title": "x"}], clock.time)
    assert found[0]["status"] is None


# --- one application ---


def test_application(filled, clock):
    shown = open_app(filled, clock)
    assert [day["date"] for day in shown["trend"]] == ["2026-12-20", "2026-12-27"]
    assert shown["trend"][0]["values"]["overall"] == 100
    assert [item["record"] for item in source_of(shown, "ado")["open"]["items"]] == ["1"]  # 2 is closed
    assert source_of(shown, "icm")["read_at"] == clock.time.isoformat()
    assert source_of(shown, "icm")["status"] == "fresh"
    lines = shown["parts"]["security"][0]["lost"]
    assert {line["rule"]: line["records"] for line in lines} == {"action_high": ["S1"], "critical_overdue": []}


def test_application_hides_governance_from_everyone(filled, clock):
    everyone = source_of(open_app(filled, clock), "governance")
    assert everyone["ids"] == []
    assert everyone["open"] == {"count": 1, "hidden": True, "items": []}
    security = source_of(open_app(filled, clock, "security"), "governance")
    assert security["ids"] == ["a-governance"]
    assert security["open"]["items"][0]["record"] == "GA-1"


def test_application_without_a_source(filled, clock):
    names = [source["name"] for source in open_app(filled, clock, app_id="b")["sources"]]
    assert "web" not in names


def test_application_without_data(two_apps, clock):
    shown = open_app(two_apps, clock)
    assert (shown["scores"], shown["trend"], shown["parts"]) == (None, [], {})


# --- one record ---


def test_record(filled, clock):
    shown = asyncio.run(views.record(filled["a"], "web", "a.example/shop", "everyone"))
    assert shown["record"]["items"][0]["title"] == "No label"
    assert asyncio.run(views.record(filled["b"], "web", "a.example/shop", "everyone")) is None


# --- data quality ---


def test_quality(filled, clock):
    async def spoil():
        state = await store.read_source_state("governance")
        state["incomplete"] = [{"app_id": "a", "record": "GA-1", "reason": "no date"}]
        state["errors"] = [{"record": "GA-2", "field": "severity"}]
        await store.save_source_state(state)
        await store.save_unknown("governance", [{"id": "GA-3", "catalog_id": "x"}] * 300, clock.time)

    asyncio.run(spoil())
    everyone = source_of(open_view("quality", clock), "governance")
    assert everyone["unknown"] == {"count": 300, "hidden": True, "items": []}
    assert everyone["incomplete"] == {"count": 1, "hidden": True, "items": []}
    assert everyone["errors"] == {"count": 1, "hidden": True, "items": []}
    assert everyone["plan"] == "approved"
    security = source_of(open_view("quality", clock, "security"), "governance")
    assert security["unknown"]["items"][0]["id"] == "GA-3"


def test_quality_lists_stale_and_never_read(filled, clock):
    clock.time += timedelta(hours=3)
    icm = source_of(open_view("quality", clock), "icm")
    assert icm["stale"] == ["a", "b"]

    async def forget():
        await store.take_lock()
        state = await store.read_source_state("icm")
        del state["apps"]["b"]
        await store.save_source_state(state)

    asyncio.run(forget())
    views.clear_cache()
    icm = source_of(open_view("quality", clock), "icm")
    assert (icm["stale"], icm["never"]) == (["a"], ["b"])
