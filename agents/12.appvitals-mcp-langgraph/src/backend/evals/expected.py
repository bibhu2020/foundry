"""A second calculation of all results, directly from the story and the catalog.

It is written from the rules in PLAN.md and imports nothing from appvitals, so that both don't share a mistake.
It works with minutes since the start of day 1, not with dates.

The history is the one of loading: each source is read once a day at 23:30, and suspicious data is rejected.
"""

import json
from collections.abc import Iterable
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parents[3] / "data"
DAY = 24 * 60
READ_AT = 23 * 60 + 30  # minute of the day
FIRST_DAY = date(2026, 9, 28)
SCORES = {"reliability": ["icm", "slo"], "sla": ["ado"], "security": ["s360", "governance"], "web": ["web"]}
STALE_MINUTES = {"icm": 120, "slo": 120, "ado": 480, "s360": 2880, "governance": 2880, "web": 2880}
ALLOWED_FAILURES = {"99.9%": Fraction(1, 1000), "99.5%": Fraction(5, 1000), "99%": Fraction(1, 100)}

STORY = json.loads((DATA / "story" / "story.json").read_text(encoding="utf-8"))
CATALOG = yaml.safe_load((DATA / "catalog.yaml").read_text(encoding="utf-8"))
BROKEN_DAYS = {(problem["source"], problem["day"]) for problem in STORY["problems"]}
REJECTED_DAYS = {(problem["source"], problem["day"]) for problem in STORY["problems"] if problem["kind"] == "empty"}


# --- the history of one application ---


def expected_history(entry: dict, days: Iterable[int]) -> dict[int, dict]:
    """The expected result of each day on which the sources are read."""
    read_days = {}  # source -> the last day on which it was read for this application
    results = {}
    scores = {}
    for day in days:
        for source, ids in entry["source_ids"].items():
            if ids != "none" and is_readable(source, ids, day):
                read_days[source] = day
        scores = expected_scores(entry, day, read_days, scores)
        results[day] = make_result(entry, day, read_days, scores)
    return results


def is_readable(source: str, ids: list[str], day: int) -> bool:
    """Whether the records of an application can be used on this day."""
    if (source, day) in BROKEN_DAYS:
        return False
    if source in ("slo", "web"):
        name, field = ("slos", "slo_id") if source == "slo" else ("scans", "property")
        return not any(item[field] in ids and day in item["missing_days"] for item in STORY[name])
    if source == "s360":
        return not any(action["severity"] == "Urgent" for action in actions_of(ids, day))
    return True


def expected_scores(entry: dict, day: int, read_days: dict, before: dict) -> dict:
    """State, value, and lost points by reason of each score."""
    scores = {}
    for name, sources in SCORES.items():
        applying = [source for source in sources if entry["source_ids"][source] != "none"]
        if not applying:
            scores[name] = {"state": "not_applicable", "value": None, "lost": {}}
        elif any(source not in read_days for source in applying):
            scores[name] = {"state": "no_data", "value": None, "lost": {}}
        elif any(is_stale(source, day, read_days[source]) for source in applying):
            old = before.get(name, {"state": "no_data", "value": None, "lost": {}})
            scores[name] = old if old["value"] is None else {**old, "state": "stale"}
        else:
            scores[name] = CALCULATIONS[name](entry["source_ids"], day, read_days)
    return scores


def is_stale(source: str, day: int, read_day: int) -> bool:
    return (source, day) in REJECTED_DAYS or (day - read_day) * DAY > STALE_MINUTES[source]


def make_result(entry: dict, day: int, read_days: dict, scores: dict) -> dict:
    """The scores with the overall health, the marks and the figures."""
    values = [score["value"] for score in scores.values() if score["value"] is not None]
    incomplete = any(score["state"] == "no_data" for score in scores.values())
    overall = None
    if values:
        overall = half_up(Fraction(sum(values), len(values)))
        if incomplete or min(values) < 70:
            overall = min(overall, 84)
    return {
        "scores": scores,
        "overall": overall,
        "color": color(overall),
        "incomplete": incomplete,
        "stale": any(score["state"] == "stale" for score in scores.values()),
        "several_problems": sum(value < 70 for value in values) >= 2,
        "figures": expected_figures(entry["source_ids"], day, read_days),
    }


# --- records as they were on the day of reading ---


def minute_of(day: int) -> int:
    return (day - 1) * DAY + READ_AT


def is_open(opened: int, ended: int | None, day: int) -> bool:
    return opened <= minute_of(day) and (ended is None or ended > minute_of(day))


def incidents_of(ids: list[str], day: int) -> list[dict]:
    """Created in the last 30 days, or still open. "minutes" is the time to mitigate, None if it is open."""
    now = minute_of(day)
    found = {}
    for incident in STORY["incidents"]:
        if incident["owning_team"] not in ids or incident["created"] > now:
            continue
        ended = incident["mitigated"] if incident["mitigated"] is not None and incident["mitigated"] <= now else None
        if ended is None or incident["created"] >= now - 30 * DAY:
            minutes = None if ended is None else ended - incident["created"]
            found[str(incident["incident_id"])] = {**incident, "minutes": minutes}
    return list(found.values())


def requests_of(ids: list[str], day: int) -> tuple[list[dict], list[dict]]:
    """Open requests, and those closed in the last 30 days."""
    now = minute_of(day)
    still_open = {}
    closed = {}
    for request in STORY["requests"]:
        if not any((request["area_path"] + "\\").startswith(path + "\\") for path in ids):
            continue
        if is_open(request["opened"], request["closed"], day):
            still_open[request["id"]] = request
        elif request["opened"] <= now and request["closed"] >= now - 30 * DAY:
            closed[request["id"]] = request
    return list(still_open.values()), list(closed.values())


def actions_of(ids: list[str], day: int) -> list[dict]:
    found = {}
    for action in STORY["actions"]:
        if action["service_id"] in ids and is_open(action["opened"], action["closed"], day):
            found[action["item_id"]] = action
    return list(found.values())


def alerts_of(ids: list[str], day: int) -> list[dict]:
    """The same CVE number counts once in a repository."""
    found = {}
    for alert in STORY["alerts"]:
        if alert["repository"] in ids and is_open(alert["opened"], alert["fixed"], day):
            found[alert["repository"], alert["cve"] or alert["alert_id"]] = alert
    return list(found.values())


def issues_of(ids: list[str], day: int) -> list[tuple[str, str]]:
    """The website and the severity of each issue."""
    found = []
    for scan in STORY["scans"]:
        for issue in scan["issues"]:
            is_there = issue["first_seen_day"] <= day and (issue["fixed_day"] is None or issue["fixed_day"] > day)
            if scan["property"] in ids and is_there:
                found.append((scan["property"], issue["severity"].lower()))
    return found


def budgets_of(ids: list[str], day: int) -> list[dict]:
    """How much of the error budget is left for each SLO."""
    found = []
    for slo in STORY["slos"]:
        if slo["slo_id"] not in ids:
            continue
        total = failed = recent = 0
        for number in range(max(1, day - 29), day + 1):
            day_total, day_good = slo["days"][number - 1]
            day_failed = day_total - day_good
            if number == day:  # the day isn't over yet
                day_failed = day_failed * READ_AT // DAY
                day_total = day_total * READ_AT // DAY
            total += day_total
            failed += day_failed
            recent += day_failed if number > day - 7 else 0
        allowed = total * ALLOWED_FAILURES[slo["target"]]
        left = max(Fraction(0), 100 - 100 * failed / allowed)
        found.append({"slo_id": slo["slo_id"], "left": left, "shrinking": recent > allowed / 4})
    return found


# --- the rules of the plan ---


def half_up(value: Fraction) -> int:
    return int(value * 2 + 1) // 2


def color(value: int | None) -> str | None:
    if value is None:
        return None
    return "green" if value >= 85 else "amber" if value >= 70 else "red"


def middle(numbers: list[int]) -> Fraction | None:
    """The median."""
    if not numbers:
        return None
    ordered = sorted(numbers)
    return Fraction(ordered[(len(ordered) - 1) // 2] + ordered[len(ordered) // 2], 2)


def make_score(*parts: dict) -> dict:
    """Each part is a dictionary: reason -> (points, IDs of records)."""
    values = [max(Fraction(0), 100 - sum(points for points, _ in part.values())) for part in parts]
    lost = {}
    for part in parts:
        lost.update({reason: (points, ids) for reason, (points, ids) in part.items() if points})
    value = half_up(sum(values) / len(values))
    return {"state": "ok", "value": value, "lost": lost}


def reliability(ids: dict, day: int, read_days: dict) -> dict:
    incidents = incidents_of(ids["icm"], day)
    part = {}
    for severity, points in ((0, 40), (1, 20), (2, 8), (3, 1)):
        same = {str(incident["incident_id"]) for incident in incidents if incident["sev"] == severity}
        part[f"sev{severity}"] = (points * len(same), same)
    mitigated = [incident for incident in incidents if incident["minutes"] is not None]
    typical = middle([incident["minutes"] for incident in mitigated]) or 0
    hours_over = 0
    while typical > 60 + 60 * hours_over:
        hours_over += 1
    part["mitigate"] = (5 * hours_over, {str(incident["incident_id"]) for incident in mitigated})
    if ids["slo"] == "none":
        return make_score(part)

    budgets = budgets_of(ids["slo"], day)
    slo_part = {}
    for budget in budgets:
        latest = f"{budget['slo_id']}_{(FIRST_DAY + timedelta(days=day - 1)).isoformat()}"
        slo_part[f"slo:{budget['slo_id']}"] = ((100 - budget["left"]) / len(budgets), {latest})
    return make_score(part, slo_part)


def sla(ids: dict, day: int, read_days: dict) -> dict:
    now = minute_of(day)
    still_open, closed = requests_of(ids["ado"], day)
    if not still_open and not closed:
        return {"state": "not_applicable", "value": None, "lost": {}}
    with_date = [(request, request["closed"]) for request in closed if request["sla_due"] is not None]
    if not with_date:
        with_date = [(request, now) for request in still_open if request["sla_due"] is not None]
    if not with_date:
        return {"state": "no_data", "value": None, "lost": {}}
    part = {}
    for request, ended in with_date:
        if ended >= request["sla_due"]:
            part[f"late:{request['id']}"] = (Fraction(100, len(with_date)), {str(request["id"])})
    old = {str(request["id"]) for request in still_open if now - request["opened"] > 90 * DAY}
    part["old"] = (min(20, 2 * len(old)), old)
    return make_score(part)


def security(ids: dict, day: int, read_days: dict) -> dict:
    """The records can be from an earlier day, but the deadlines are compared with now."""
    lost = {"action_high": [], "action_other": [], "critical_overdue": [], "high_overdue": [], "critical_open": []}
    for action in actions_of(ids["s360"], read_days["s360"]):
        if action["due_day"] is not None and action["due_day"] < day:
            lost["action_high" if action["severity"] == "High" else "action_other"].append(action["item_id"])
    for alert in alerts_of(ids["governance"], read_days["governance"]):
        if alert["deadline_day"] is None or alert["severity"] not in ("critical", "high"):
            continue
        if alert["deadline_day"] < day:
            lost[f"{alert['severity']}_overdue"].append(alert["alert_id"])
        elif alert["severity"] == "critical":
            lost["critical_open"].append(alert["alert_id"])
    points = {"action_high": 10, "action_other": 3, "critical_overdue": 15, "high_overdue": 5, "critical_open": 2}
    return make_score({reason: (points[reason] * len(found), set(found)) for reason, found in lost.items()})


def web(ids: dict, day: int, read_days: dict) -> dict:
    issues = issues_of(ids["web"], read_days["web"])
    part = {}
    for severity, points in (("high", Fraction(10)), ("medium", Fraction(3)), ("low", Fraction(1, 2))):
        sites = [site for site, found in issues if found == severity]
        part[f"web_{severity}"] = (points * len(sites), set(sites))
    return make_score(part)


CALCULATIONS = {"reliability": reliability, "sla": sla, "security": security, "web": web}


# --- figures. Those of a source that isn't read come from its last good day ---


def expected_figures(ids: dict, day: int, read_days: dict) -> dict:
    """Only for days on which each source was read, or read shortly before. See figures_are_comparable."""
    figures = dict.fromkeys(("incidents", "slos", "requests", "actions", "vulnerabilities", "web"))
    if "icm" in read_days:
        incidents = incidents_of(ids["icm"], day)
        causes = [incident["root_cause"] for incident in incidents if incident["minutes"] is not None]
        typical = middle([incident["minutes"] for incident in incidents if incident["minutes"] is not None])
        figures["incidents"] = {f"sev{sev}": sum(item["sev"] == sev for item in incidents) for sev in range(4)}
        figures["incidents"]["open"] = sum(incident["minutes"] is None for incident in incidents)
        figures["incidents"]["minutes_to_mitigate"] = None if typical is None else half_up(typical)
        figures["incidents"]["repeats"] = {cause: causes.count(cause) for cause in causes if causes.count(cause) > 1}
    if "slo" in read_days:
        figures["slos"] = {
            budget["slo_id"]: (round(float(budget["left"]), 2), budget["shrinking"])
            for budget in budgets_of(ids["slo"], day)
        }
    if "ado" in read_days:
        now = minute_of(day)
        still_open, closed = requests_of(ids["ado"], day)
        figures["requests"] = {
            "open": len(still_open),
            "past_sla": sum(request["sla_due"] is not None and request["sla_due"] <= now for request in still_open),
            "older_than_90_days": sum(now - request["opened"] > 90 * DAY for request in still_open),
            "closed": len(closed),
            "closed_late": sum(item["sla_due"] is not None and item["closed"] >= item["sla_due"] for item in closed),
        }
    if "s360" in read_days:
        actions = actions_of(ids["s360"], read_days["s360"])
        overdue = [action for action in actions if action["due_day"] is not None and action["due_day"] < day]
        figures["actions"] = {
            "open": len(actions),
            "overdue": len(overdue),
            "overdue_high": sum(action["severity"] == "High" for action in overdue),
        }
    if "governance" in read_days:
        alerts = alerts_of(ids["governance"], read_days["governance"])
        severities = [alert["severity"] for alert in alerts]
        figures["vulnerabilities"] = {name: severities.count(name) for name in ("critical", "high", "medium", "low")}
        figures["vulnerabilities"]["overdue"] = sum(
            alert["deadline_day"] is not None and alert["deadline_day"] < day for alert in alerts
        )
    if "web" in read_days:
        severities = [severity for _, severity in issues_of(ids["web"], read_days["web"])]
        figures["web"] = {severity: severities.count(severity) for severity in ("high", "medium", "low")}
    return figures


def figures_are_comparable(source: str, day: int, ids: list[str]) -> bool:
    """Figures of IcM, SLO and ADO depend on the time of reading. On a day without reading, they are left out."""
    return source not in ("icm", "slo", "ado") or is_readable(source, ids, day)
