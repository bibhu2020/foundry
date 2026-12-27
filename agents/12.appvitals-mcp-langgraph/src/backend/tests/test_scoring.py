"""Each rule at, below and above its limit, and every state."""

import asyncio
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest
from appvitals import scoring, store
from appvitals.catalog import App
from appvitals.plans import load_plans
from appvitals.rules import load_rules

NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)
RULES = load_rules()
PLANS = load_plans()
SOURCES = ("icm", "slo", "ado", "s360", "governance", "web")
SECOND = timedelta(seconds=1)


def ago(**time):
    return (NOW - timedelta(**time)).isoformat()


def incident(severity=3, created=None, minutes=30, number=1, cause=None):
    created = created or ago(days=1)
    mitigated = None
    if minutes is not None:
        mitigated = (datetime.fromisoformat(created) + timedelta(minutes=minutes)).isoformat()
    return {
        "id": str(number),
        "severity": severity,
        "title": "x",
        "cause": cause,
        "created_at": created,
        "mitigated_at": mitigated,
    }


def slo_day(failed=0, total=1000, target="0.99", day="2026-12-20", slo_id="a"):
    numbers = {"target": target, "total": total, "good": total - failed}
    return {"id": f"{slo_id}_{day}", "slo_id": slo_id, "name": slo_id.upper(), "day": day, **numbers}


def request(number=1, opened=None, closed=None, sla=None):
    return {"id": str(number), "opened_at": opened or ago(days=5), "closed_at": closed, "sla_at": sla}


def action(severity="high", due=None):
    return {"id": "1", "severity": severity, "due_at": due}


def vulnerability(severity="critical", due=None):
    return {"id": "1", "severity": severity, "fix_by": due}


def scan(*severities):
    return {"id": "a.example", "items": [{"severity": severity} for severity in severities]}


def app(*without):
    return App("a", "A", "Org", "Team", 1, {source: None if source in without else ["x"] for source in SOURCES})


def calculate(records=None, statuses=None, previous=None, now=NOW, rules=RULES, without=()):
    """A result in which all other sources have no records."""
    all_records = {**{source: [] for source in SOURCES}, **(records or {})}
    fresh = {source: "none" if source in without else "fresh" for source in SOURCES}
    return scoring.calculate(app(*without), all_records, {**fresh, **(statuses or {})}, 0, previous, now, rules)


def rules_of(part):
    return {line["rule"]: line["points"] for line in part["lost"]}


# --- arithmetic ---


@pytest.mark.parametrize(("value", "expected"), [("84.5", 85), ("84.49", 84), ("0.5", 1), ("85.5", 86), ("0", 0)])
def test_rounding(value, expected):
    assert scoring.round_score(Fraction(value)) == expected


@pytest.mark.parametrize(("value", "color"), [(100, "green"), (85, "green"), (84, "amber"), (70, "amber"), (69, "red")])
def test_colors(value, color):
    assert scoring.color_of(value, RULES) == color


def test_part_below_zero():
    part = scoring.incident_part([incident(0, number=number) for number in range(3)], NOW, RULES)
    assert part["value"] == 0
    assert rules_of(part) == {"sev0": 120, "limit": -20}
    assert part["lost"][-1]["reason"] == "20 more points aren't counted, because a score can't be below 0"


# --- incidents ---


def test_each_severity():
    part = scoring.incident_part([incident(severity, number=severity) for severity in range(5)], NOW, RULES)
    assert rules_of(part) == {"sev0": 40, "sev1": 20, "sev2": 8, "sev3": 1}
    assert part["lost"][0] == {
        "rule": "sev0",
        "points": 40,
        "reason": "1 Sev 0 incident",
        "source": "icm",
        "records": ["0"],
    }


def test_incident_of_30_days_ago():
    at_limit = incident(created=ago(days=30))
    too_old = incident(created=(NOW - timedelta(days=30) - SECOND).isoformat())
    still_open = incident(created=ago(days=300), minutes=None)
    assert scoring.incident_part([at_limit], NOW, RULES)["value"] == 99
    assert scoring.incident_part([too_old], NOW, RULES)["value"] == 100
    assert scoring.incident_part([still_open], NOW, RULES)["value"] == 99


@pytest.mark.parametrize(("minutes", "points"), [(60, None), (61, 5), (120, 5), (121, 10), (180, 10)])
def test_time_to_mitigate(minutes, points):
    part = scoring.incident_part([incident(minutes=minutes)], NOW, RULES)
    assert rules_of(part).get("mitigate") == points


def test_median_of_mitigated_incidents():
    incidents = [incident(minutes=minutes, number=minutes or 0) for minutes in (50, 71, 1000, 20, None)]
    part = scoring.incident_part(incidents, NOW, RULES)
    assert part["lost"][-1]["reason"] == "Median time to mitigate is 61 minutes, 1 started hour over 60"  # 60.5
    assert "0" not in part["lost"][-1]["records"]


# --- SLOs ---


@pytest.mark.parametrize(
    ("failed", "target", "total", "left"),
    [(0, "0.99", 1000, 100), (4, "0.99", 1000, 60), (10, "0.99", 1000, 0), (30, "0.99", 1000, 0)]
    + [(0, "1", 1000, 100), (1, "1", 1000, 0), (0, "0.99", 0, 100)],
)
def test_error_budget(failed, target, total, left):
    assert scoring.error_budget([slo_day(failed, total, target)], NOW)[0] == left


@pytest.mark.parametrize(("failed", "day", "shrinking"), [(2, 21, False), (3, 21, True), (9, 20, False)])
def test_shrinking(failed, day, shrinking):
    days = [slo_day(failed, day=f"2026-12-{day}")]  # 10 may fail in 30 days
    assert scoring.error_budget(days, NOW)[1] == shrinking


def test_only_30_days_count():
    days = [slo_day(1000, day="2026-11-27"), slo_day(4, day="2026-11-28")]
    part = scoring.slo_part(days, NOW)
    assert part["value"] == 60
    assert part["lost"][0]["reason"] == "A: 60% of the error budget is left"


def test_several_slos():
    part = scoring.slo_part([slo_day(4), slo_day(0, slo_id="b"), slo_day(4, day="2026-12-21")], NOW)
    assert part["value"] == 80  # 60 and 100
    assert part["lost"][0]["records"] == ["a_2026-12-21"]


# --- requests ---


def test_closed_requests():
    closed = ago(days=2)
    in_time = request(1, closed=closed, sla=(NOW - timedelta(days=2) + SECOND).isoformat())
    late = request(2, closed=closed, sla=closed)
    long_ago = request(3, opened=ago(days=60), closed=ago(days=31), sla=ago(days=40))
    still_open = request(4, sla=ago(days=1))
    without_date = request(5, closed=closed)
    part = scoring.sla_part([in_time, late, long_ago, still_open, without_date], NOW, RULES)
    assert part["value"] == 50
    assert part["lost"][0]["reason"] == "Closed after its SLA"
    assert rules_of(part) == {"late:2": 50}


def test_only_open_requests():
    not_yet = request(1, sla=(NOW + SECOND).isoformat())
    right_now = request(2, sla=NOW.isoformat())
    part = scoring.sla_part([not_yet, right_now], NOW, RULES)
    assert rules_of(part) == {"late:2": 50}
    assert part["lost"][0]["reason"] == "Open and past its SLA"


@pytest.mark.parametrize(("count", "points"), [(1, 2), (9, 18), (10, 20), (11, 20)])
def test_old_requests(count, points):
    old = [request(number, opened=ago(days=91), sla=ago(days=-1)) for number in range(count)]
    assert rules_of(scoring.sla_part(old, NOW, RULES)) == {"old": points}


def test_request_of_exactly_90_days():
    assert scoring.sla_part([request(opened=ago(days=90), sla=ago(days=-1))], NOW, RULES)["value"] == 100


@pytest.mark.parametrize(
    ("requests", "state"),
    [
        ([], "not_applicable"),
        ([request(closed=ago(days=31), sla=ago(days=1))], "not_applicable"),
        ([request()], "no_data"),
        ([request(closed=ago(days=1))], "no_data"),
    ],
)
def test_nothing_to_count(requests, state):
    score = calculate({"ado": requests})["scores"]["sla"]
    assert (score["state"], score["value"], score["color"]) == (state, None, None)


# --- security and web ---


@pytest.mark.parametrize(
    ("kind", "severity", "overdue", "in_time"),
    [
        ("action", "critical", 10, 0),
        ("action", "high", 10, 0),
        ("action", "medium", 3, 0),
        ("action", "low", 3, 0),
        ("vulnerability", "critical", 15, 2),
        ("vulnerability", "high", 5, 0),
        ("vulnerability", "medium", 0, 0),
        ("vulnerability", "low", 0, 0),
    ],
)
def test_security_rules(kind, severity, overdue, in_time):
    for due, points in ((NOW, overdue), (NOW + SECOND, in_time), (None, 0)):
        date = due.isoformat() if due else None
        actions = [action(severity, date)] if kind == "action" else []
        vulnerabilities = [vulnerability(severity, date)] if kind == "vulnerability" else []
        assert scoring.security_part(actions, vulnerabilities, NOW, RULES)["value"] == 100 - points


def test_plural():
    due = ago(days=1)
    part = scoring.security_part([], [vulnerability(due=due), vulnerability(due=due)], NOW, RULES)
    assert part["lost"][0]["reason"] == "2 critical vulnerabilities past their deadline"


def test_web_rules():
    part = scoring.web_part([scan("critical", "high", "medium", "low"), scan("low")], RULES)
    assert rules_of(part) == {"web_high": 20, "web_medium": 3, "web_low": 1}
    assert part["lost"][0]["records"] == ["a.example"]


# --- states ---


def state(read_at=None, **changes):
    apps = {"a": {"read_at": read_at}} if read_at else {}
    return {"apps": apps, "waiting": None, "rejected": False, "incomplete": [], **changes}


@pytest.mark.parametrize(("source", "hours"), [("icm", 2), ("slo", 2), ("ado", 8), ("s360", 48), ("web", 48)])
def test_stale_after_twice_the_schedule(source, hours):
    at_limit = NOW - timedelta(hours=hours)
    for read_at, status in ((at_limit, "fresh"), (at_limit - SECOND, "stale")):
        assert scoring.source_status(app(), source, state(read_at.isoformat()), PLANS[source], NOW) == status


def test_other_statuses():
    now = NOW.isoformat()
    plan = PLANS["web"]
    assert scoring.source_status(app("web"), "web", state(now), plan, NOW) == "none"
    assert scoring.source_status(app(), "web", state(), plan, NOW) == "never"
    assert scoring.source_status(app(), "web", state(now, waiting={"at": now}), plan, NOW) == "stale"
    assert scoring.source_status(app(), "web", state(now, rejected=True), plan, NOW) == "stale"
    assert scoring.source_status(app(), "web", state(now), None, NOW) == "stale"  # the plan can't be used


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        (["none", "none"], "not_applicable"),
        (["fresh", "never"], "no_data"),
        (["stale", "never"], "no_data"),
        (["fresh", "stale"], "stale"),
        (["fresh", "none"], "ok"),
    ],
)
def test_score_state(statuses, expected):
    assert scoring.score_state(statuses) == expected


def test_stale_keeps_the_last_score():
    yesterday = NOW - timedelta(days=1)
    before = calculate({"web": [scan("high")]}, now=yesterday)
    result = calculate({"web": [scan()]}, {"web": "stale"}, before, rules={**RULES, "version": 2})
    score = result["scores"]["web"]
    assert (score["state"], score["value"], score["as_of"], score["rules_version"]) == ("stale", 90, "2026-12-26", 1)
    assert score["parts"] == before["scores"]["web"]["parts"]
    assert result["overall"]["stale"]
    assert result["scores"]["security"]["rules_version"] == 2


@pytest.mark.parametrize("before", ["nothing", "no_data", "not_applicable"])
def test_stale_without_a_score_to_keep(before):
    previous = None
    if before != "nothing":
        requests = [request()] if before == "no_data" else []
        previous = calculate({"ado": requests})
    score = calculate({}, {"ado": "stale"}, previous)["scores"]["sla"]
    assert score["state"] == ("not_applicable" if before == "not_applicable" else "no_data")
    assert score["value"] is None


def test_reliability_without_an_slo():
    records = {"icm": [incident(1)], "slo": None}
    assert calculate(records, without=("slo",))["scores"]["reliability"]["value"] == 80


# --- overall health ---


def score(value, state="ok"):
    return {"value": value, "state": state, "color": None if value is None else scoring.color_of(value, RULES)}


@pytest.mark.parametrize(
    ("scores", "value", "color", "incomplete", "stale"),
    [
        ([score(78), score(88), score(59), score(88)], 78, "amber", False, False),
        ([score(100), score(100), score(100), score(69)], 84, "amber", False, False),
        ([score(100), score(100), score(100), score(70)], 93, "green", False, False),
        ([score(100), score(100), score(None, "no_data")], 84, "amber", True, False),
        ([score(100), score(None, "not_applicable")], 100, "green", False, False),
        ([score(100), score(90, "stale")], 95, "green", False, True),
        ([score(84), score(85)], 85, "green", False, False),
        ([score(50), score(None, "no_data")], 50, "red", True, False),
        ([score(None, "no_data"), score(None, "not_applicable")], None, None, True, False),
    ],
)
def test_overall(scores, value, color, incomplete, stale):
    overall = scoring.overall_health(dict(enumerate(scores)), RULES)
    assert (overall["value"], overall["color"]) == (value, color)
    assert (overall["incomplete"], overall["stale"]) == (incomplete, stale)
    assert overall["state"] == ("no_data" if value is None else "ok")


def test_several_problems():
    red_web = {"web": [scan(*["high"] * 4)]}  # 60
    assert not calculate(red_web)["several_problems"]
    assert not calculate({**red_web, "icm": [incident(0)]})["several_problems"]  # reliability: (60 + 100) / 2 = 80
    assert calculate({**red_web, "s360": [action(due=ago(days=1))] * 4})["several_problems"]


# --- figures ---


def test_figures():
    records = {
        "icm": [
            incident(1, number=1, cause="A", minutes=95),
            incident(4, number=2, cause="A"),
            incident(2, minutes=None),
        ],
        "slo": [slo_day(4)],
        "ado": [request(1, sla=ago(days=1)), request(2, closed=ago(days=1), sla=ago(days=2)), request(3)],
        "s360": [action(due=ago(days=1)), action("low", ago(days=1)), action()],
        "governance": [vulnerability(due=ago(days=1)), vulnerability("low")],
        "web": None,
    }
    figures = calculate(records, {"web": "never"})["figures"]
    assert figures["incidents"] == {
        "sev0": 0,
        "sev1": 1,
        "sev2": 1,
        "sev3": 0,
        "open": 1,
        "minutes_to_mitigate": 63,
        "repeats": [{"cause": "A", "count": 2}],
    }
    assert figures["slos"] == [{"slo_id": "a", "name": "A", "target": 99.0, "left": 60.0, "shrinking": False}]
    assert figures["requests"] == {"open": 2, "past_sla": 1, "older_than_90_days": 0, "closed": 1, "closed_late": 1}
    assert figures["actions"] == {"open": 3, "overdue": 2, "overdue_high": 1}
    assert figures["vulnerabilities"] == {"critical": 1, "high": 0, "medium": 0, "low": 1, "overdue": 1}
    assert figures["web"] is None


# --- calculating and saving ---


@pytest.fixture
def world(containers, clock, monkeypatch):
    """One application whose sources were all read right now."""
    monkeypatch.setattr(scoring, "get_apps", lambda: {"a": app()})
    monkeypatch.setattr(scoring, "last_statuses", {})
    asyncio.run(store.take_lock())
    for source in SOURCES:
        source_state = asyncio.run(store.read_source_state(source))
        source_state["apps"]["a"] = {"read_at": NOW.isoformat()}
        asyncio.run(store.save_source_state(source_state))
        snapshot = {"id": source, "app_id": "a", "source": source, "status": "used", "records": []}
        snapshot |= {"collected_at": NOW.isoformat(), "used_from": NOW.isoformat()}
        asyncio.run(store.save_snapshot(snapshot))
    return containers


def update(now=NOW):
    asyncio.run(scoring.update_results(["a"], now))


def changed(now=NOW):
    return scoring.changed_statuses(asyncio.run(scoring.read_states()), PLANS, now)


def test_one_result_a_day(world, clock):
    source_state = asyncio.run(store.read_source_state("s360"))
    source_state["incomplete"] = [{"app_id": "a"}, {"app_id": "b"}, {"app_id": "a"}]
    asyncio.run(store.save_source_state(source_state))
    update()
    update()
    assert len(world["scores"].items) == 1
    result = world["scores"].items["a", "2026-12-27"]
    assert result["left_out"] == 2
    until = datetime(2028, 1, 27, 12, tzinfo=UTC)
    assert result["ttl"] == (until - NOW).total_seconds()

    clock.time += timedelta(days=1)
    asyncio.run(store.take_lock())
    update(clock.time)
    tomorrow = world["scores"].items["a", "2026-12-28"]
    assert tomorrow["scores"]["reliability"]["state"] == "stale"
    assert tomorrow["scores"]["reliability"]["as_of"] == "2026-12-27"
    assert tomorrow["scores"]["security"]["state"] == "ok"


def test_no_result_without_the_lock(world):
    asyncio.run(store.release_lock())
    with pytest.raises(store.NoLock):
        update()
    assert world["scores"].items == {}


def test_changed_statuses(world):
    assert changed() == ["a"]  # after a start, all
    update()
    assert changed() == []
    later = NOW + timedelta(hours=2, seconds=1)
    assert changed(later) == ["a"]  # two sources have become stale
    update(later)
    assert changed(later) == []
    source_state = asyncio.run(store.read_source_state("web"))
    source_state["waiting"] = {"collection": "web_1"}
    asyncio.run(store.save_source_state(source_state))
    assert changed(later) == ["a"]


def test_months_later():
    assert store.months_later(datetime(2026, 12, 31), 13) == datetime(2028, 1, 31)
    assert store.months_later(datetime(2026, 1, 31), 13) == datetime(2027, 2, 28)


# --- comparing ---


def test_compare_values():
    old = {"value": 88, "rules_version": 1}
    assert scoring.compare_values({"value": 78, "rules_version": 1}, old) == -10
    assert scoring.compare_values({"value": 78, "rules_version": 2}, old) == "not_comparable"
    assert scoring.compare_values({"value": None, "rules_version": None}, old) is None
    assert scoring.compare_values(old, None) is None


def test_explain_change():
    old = calculate({"web": [scan("high", "high", "medium", "low")]})["scores"]["web"]
    new = calculate({"web": [scan("high", "low", "low", "low")]})["scores"]["web"]
    assert scoring.explain_change(new, old) == [
        {"rule": "web_high", "reason": "1 web issue of high severity", "points": 10, "kind": "less"},
        {"rule": "web_medium", "reason": "1 web issue of medium severity", "points": 3, "kind": "gone"},
        {"rule": "web_low", "reason": "3 web issues of low severity", "points": -1, "kind": "more"},
    ]
    assert scoring.explain_change(old, scoring.empty_score("no_data"))[0]["kind"] == "new"
    assert scoring.explain_change(old, old) == []
