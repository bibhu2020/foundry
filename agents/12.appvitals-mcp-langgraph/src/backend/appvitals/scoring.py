"""Scores, their states, the lost points and the daily figures. No source and no AI model is called here."""

import asyncio
import math
from collections import Counter
from datetime import datetime, timedelta
from fractions import Fraction
from statistics import median

from appvitals import store
from appvitals.catalog import App, get_apps
from appvitals.config import PARALLEL
from appvitals.models import Plan
from appvitals.plans import load_plans
from appvitals.rules import load_rules

SCORE_SOURCES = {
    "reliability": ["icm", "slo"],
    "sla": ["ado"],
    "security": ["s360", "governance"],
    "web": ["web"],
}
WINDOW = timedelta(days=30)

scoring_lock = asyncio.Lock()
last_statuses = {}  # application -> status of its sources when it was last calculated


# --- small helpers. All arithmetic uses fractions, so that 84.5 is exactly 84.5 ---


def round_score(value: Fraction) -> int:
    """84.5 -> 85. Python's round() would give 84."""
    return math.floor(value + Fraction(1, 2))


def color_of(value: int, rules: dict) -> str:
    """The color of a score."""
    if value >= rules["colors"]["green"]:
        return "green"
    if value >= rules["colors"]["amber"]:
        return "amber"
    return "red"


def is_overdue(deadline: str, now: datetime) -> bool:
    """Whether a deadline has passed."""
    return datetime.fromisoformat(deadline) <= now


def in_last_30_days(time: str, now: datetime) -> bool:
    """Whether something happened in the last 30 days."""
    return now - WINDOW <= datetime.fromisoformat(time) <= now


def show_number(value: Fraction) -> str:
    """81 -> "81", 99.954 -> "99.95", 99.5 -> "99.5"."""
    return f"{round(float(value), 2):g}"


def count_text(count: int, one: str, many: str) -> str:
    """ "1 item" or "2 items"."""
    return f"{count} {one if count == 1 else many}"


def ids_of(records: list[dict]) -> list[str]:
    """The IDs of these records."""
    return [record["id"] for record in records]


# --- parts and lost points ---


def make_line(rule: str, points, reason: str, source: str | None, records: list[str]) -> dict:
    """Some lost points with their reason, and the records behind them."""
    return {"rule": rule, "points": points, "reason": reason, "source": source, "records": records}


def make_part(name: str, lines: list[dict]) -> dict:
    """A part of a score: 100 minus the lost points, but not below 0. The lines always add up to what is lost."""
    value = 100 - sum(line["points"] for line in lines)
    if value < 0:
        reason = f"{show_number(-value)} more points aren't counted, because a score can't be below 0"
        lines = [*lines, make_line("limit", value, reason, None, [])]
        value = 0
    return {"name": name, "value": value, "lost": lines}


def counted_incidents(records: list[dict], now: datetime) -> list[dict]:
    """Incidents of the last 30 days, and open ones whatever their age."""
    found = []
    for incident in records:
        if incident["mitigated_at"] is None or in_last_30_days(incident["created_at"], now):
            found.append(incident)
    return found


def median_minutes(incidents: list[dict]) -> Fraction | None:
    """The median time to mitigate. None if nothing was mitigated."""
    minutes = []
    for incident in incidents:
        if incident["mitigated_at"] is not None:
            took = datetime.fromisoformat(incident["mitigated_at"]) - datetime.fromisoformat(incident["created_at"])
            minutes.append(Fraction(took // timedelta(seconds=1), 60))
    return median(minutes) if minutes else None


def incident_part(records: list[dict], now: datetime, rules: dict) -> dict:
    """Incidents by severity, and the time to mitigate them."""
    counted = counted_incidents(records, now)
    lines = []
    for severity, points in rules["incidents"]["points"].items():
        same = [incident for incident in counted if incident["severity"] == severity]
        if same:
            reason = count_text(len(same), f"Sev {severity} incident", f"Sev {severity} incidents")
            lines.append(make_line(f"sev{severity}", len(same) * points, reason, "icm", ids_of(same)))

    allowed = rules["incidents"]["minutes"]
    minutes = median_minutes(counted)
    if minutes is not None and minutes > allowed:
        hours = math.ceil((minutes - allowed) / 60)
        over = count_text(hours, "started hour", "started hours")
        reason = f"Median time to mitigate is {round_score(minutes)} minutes, {over} over {allowed}"
        mitigated = [incident for incident in counted if incident["mitigated_at"] is not None]
        points = hours * rules["incidents"]["points_per_hour"]
        lines.append(make_line("mitigate", points, reason, "icm", ids_of(mitigated)))
    return make_part("Incidents", lines)


def slo_days(records: list[dict], now: datetime) -> dict[str, list[dict]]:
    """The results of the last 30 days for each SLO, oldest first."""
    first = (now - timedelta(days=29)).date().isoformat()
    today = now.date().isoformat()
    by_slo = {}
    for record in sorted(records, key=lambda record: (record["slo_id"], record["day"])):
        if first <= record["day"] <= today:
            by_slo.setdefault(record["slo_id"], []).append(record)
    return by_slo


def error_budget(days: list[dict], now: datetime) -> tuple[Fraction, bool]:
    """How much of the error budget is left in percent, and whether it shrinks quickly."""
    first_recent = (now - timedelta(days=6)).date().isoformat()
    total = sum(day["total"] for day in days)
    failed = sum(day["total"] - day["good"] for day in days)
    recent = sum(day["total"] - day["good"] for day in days if day["day"] >= first_recent)
    target = Fraction(days[-1]["target"])
    allowed = (1 - target) * total
    if allowed == 0:  # a target of 100%, or no traffic
        left = Fraction(100 if failed == 0 else 0)
        return left, recent > 0
    left = 100 * (1 - Fraction(failed) / allowed)
    return min(Fraction(100), max(Fraction(0), left)), recent > allowed / 4


def slo_part(records: list[dict], now: datetime) -> dict:
    """The average error budget that is left."""
    by_slo = slo_days(records, now)
    lines = []
    for slo_id, days in by_slo.items():
        left, _ = error_budget(days, now)
        if left < 100:
            reason = f"{days[-1]['name']}: {show_number(left)}% of the error budget is left"
            lines.append(make_line(f"slo:{slo_id}", (100 - left) / len(by_slo), reason, "slo", [days[-1]["id"]]))
    return make_part("SLO", lines)


def sla_part(records: list[dict], now: datetime, rules: dict) -> dict | str:
    """The share of requests within their SLA. Or the state, if there is nothing to count."""
    still_open = [request for request in records if request["closed_at"] is None]
    closed = [r for r in records if r["closed_at"] is not None and in_last_30_days(r["closed_at"], now)]
    counted = [request for request in closed if request["sla_at"] is not None]
    late = [
        request for request in counted if is_overdue(request["sla_at"], datetime.fromisoformat(request["closed_at"]))
    ]
    reason = "Closed after its SLA"
    if not counted:
        counted = [request for request in still_open if request["sla_at"] is not None]
        late = [request for request in counted if is_overdue(request["sla_at"], now)]
        reason = "Open and past its SLA"
    if not counted:
        return "no_data" if still_open or closed else "not_applicable"

    lines = []
    for request in late:
        lines.append(make_line(f"late:{request['id']}", Fraction(100, len(counted)), reason, "ado", [request["id"]]))
    old = old_requests(still_open, now, rules)
    if old:
        points = min(rules["sla"]["most"], len(old) * rules["sla"]["points"])
        what = f"older than {rules['sla']['old_days']} days"
        reason = count_text(len(old), f"open request {what}", f"open requests {what}")
        lines.append(make_line("old", points, reason, "ado", ids_of(old)))
    return make_part("SLA and delivery", lines)


def old_requests(still_open: list[dict], now: datetime, rules: dict) -> list[dict]:
    """Open requests that were opened more than 90 days ago."""
    limit = now - timedelta(days=rules["sla"]["old_days"])
    return [request for request in still_open if datetime.fromisoformat(request["opened_at"]) < limit]


def security_part(actions: list[dict], vulnerabilities: list[dict], now: datetime, rules: dict) -> dict:
    """Overdue S360 items and vulnerabilities. Records without a date cost nothing."""
    found = {rule: [] for rule in rules["security"]}
    for action in actions:
        if action["due_at"] is not None and is_overdue(action["due_at"], now):
            is_high = action["severity"] in ("high", "critical")
            found["action_high" if is_high else "action_other"].append(action["id"])
    for vulnerability in vulnerabilities:
        if vulnerability["fix_by"] is None:
            continue
        overdue = is_overdue(vulnerability["fix_by"], now)
        if vulnerability["severity"] == "critical":
            found["critical_overdue" if overdue else "critical_open"].append(vulnerability["id"])
        elif vulnerability["severity"] == "high" and overdue:
            found["high_overdue"].append(vulnerability["id"])

    texts = {
        "action_high": ("overdue S360 item of high severity", "overdue S360 items of high severity"),
        "action_other": ("other overdue S360 item", "other overdue S360 items"),
        "critical_overdue": (
            "critical vulnerability past its deadline",
            "critical vulnerabilities past their deadline",
        ),
        "high_overdue": ("high vulnerability past its deadline", "high vulnerabilities past their deadline"),
        "critical_open": (
            "critical vulnerability still within its deadline",
            "critical vulnerabilities still within their deadline",
        ),
    }
    lines = []
    for rule, records in found.items():
        if records:
            source = "s360" if rule.startswith("action") else "governance"
            reason = count_text(len(records), *texts[rule])
            lines.append(make_line(rule, len(records) * rules["security"][rule], reason, source, records))
    return make_part("Security compliance", lines)


def web_issues(scans: list[dict]) -> dict[str, list[str]]:
    """For each severity, the scan of each issue. "critical" counts as "high"."""
    found = {"high": [], "medium": [], "low": []}
    for scan in scans:
        for issue in scan["items"]:
            severity = "high" if issue["severity"] == "critical" else issue["severity"]
            found[severity].append(scan["id"])
    return found


def web_part(scans: list[dict], rules: dict) -> dict:
    """All issues of all websites."""
    lines = []
    for severity, scan_ids in web_issues(scans).items():
        if scan_ids:
            what = f"of {severity} severity"
            reason = count_text(len(scan_ids), f"web issue {what}", f"web issues {what}")
            points = len(scan_ids) * rules["web"][severity]
            lines.append(make_line(f"web_{severity}", points, reason, "web", sorted(set(scan_ids))))
    return make_part("Web compliance", lines)


# --- states ---


def stale_after(plan: Plan) -> timedelta:
    """Twice the schedule."""
    if plan.schedule == "hourly":
        return timedelta(hours=2)
    if plan.schedule == "every 4 hours":
        return timedelta(hours=8)
    return timedelta(hours=48)


def source_status(app: App, source: str, state: dict, plan: Plan | None, now: datetime) -> str:
    """Whether what we know about an application from a source is none, never, stale or fresh."""
    if app.source_ids.get(source) is None:
        return "none"  # doesn't apply
    if app.id not in state["apps"]:
        return "never"  # not read yet
    if plan is None or state["waiting"] or state["rejected"]:
        return "stale"
    age = now - datetime.fromisoformat(state["apps"][app.id]["read_at"])
    return "stale" if age > stale_after(plan) else "fresh"


def app_statuses(app: App, states: dict[str, dict], plans: dict[str, Plan], now: datetime) -> dict[str, str]:
    """The status of each source of an application."""
    return {source: source_status(app, source, states[source], plans.get(source), now) for source in app.source_ids}


def score_state(statuses: list[str]) -> str:
    """The state of a score, from the statuses of its sources."""
    applying = [status for status in statuses if status != "none"]
    if not applying:
        return "not_applicable"
    if "never" in applying:
        return "no_data"
    if "stale" in applying:
        return "stale"
    return "ok"


# --- one result ---


def calculate(
    app: App,
    records: dict[str, list[dict] | None],
    statuses: dict[str, str],
    left_out: int,
    previous: dict | None,
    now: datetime,
    rules: dict,
) -> dict:
    """The result of one application. Records are by source, None if there are none yet. No database, no clock."""
    scores = {}
    for name, sources in SCORE_SOURCES.items():
        state = score_state([statuses[source] for source in sources])
        if state == "ok":
            scores[name] = calculate_score(name, records, statuses, now, rules)
        elif state == "stale":
            scores[name] = keep_score(previous["scores"][name] if previous else None)
        else:
            scores[name] = empty_score(state)
    red_scores = [score for score in scores.values() if score["color"] == "red"]
    result = {
        "id": now.date().isoformat(),
        "app_id": app.id,
        "calculated_at": now.isoformat(),
        "rules_version": rules["version"],
        "scores": scores,
        "overall": overall_health(scores, rules),
        "several_problems": len(red_scores) >= rules["overall"]["problems"],
        "left_out": left_out,
        "figures": make_figures(records, now, rules),
    }
    return as_saved(result)


def empty_score(state: str) -> dict:
    """A score without a value."""
    return {"state": state, "value": None, "color": None, "as_of": None, "rules_version": None, "parts": []}


def keep_score(old: dict | None) -> dict:
    """The last score, marked as stale. Without one, there is nothing to keep."""
    if old is None:
        return empty_score("no_data")
    if old["value"] is None:
        return empty_score(old["state"])
    return {**old, "state": "stale"}


def calculate_score(name: str, records: dict, statuses: dict[str, str], now: datetime, rules: dict) -> dict:
    """One score whose sources were all read."""
    if name == "reliability":
        parts = [incident_part(records["icm"], now, rules)]
        if statuses["slo"] != "none":
            parts.append(slo_part(records["slo"], now))
    elif name == "sla":
        parts = [sla_part(records["ado"], now, rules)]
        if isinstance(parts[0], str):
            return empty_score(parts[0])
    elif name == "security":
        parts = [security_part(records["s360"], records["governance"], now, rules)]
    else:
        parts = [web_part(records["web"], rules)]

    value = round_score(Fraction(sum(part["value"] for part in parts)) / len(parts))
    return {
        "state": "ok",
        "value": value,
        "color": color_of(value, rules),
        "as_of": now.date().isoformat(),
        "rules_version": rules["version"],
        "parts": parts,
    }


def overall_health(scores: dict[str, dict], rules: dict) -> dict:
    """The average of the scores that have a value. It can't be green if one is red or has no data."""
    values = [score["value"] for score in scores.values() if score["value"] is not None]
    incomplete = any(score["state"] == "no_data" for score in scores.values())
    stale = any(score["state"] == "stale" for score in scores.values())
    if not values:
        return {"state": "no_data", "value": None, "color": None, "incomplete": incomplete, "stale": stale}
    value = round_score(Fraction(sum(values), len(values)))
    if incomplete or any(score["color"] == "red" for score in scores.values()):
        value = min(value, rules["overall"]["most"])
    return {"state": "ok", "value": value, "color": color_of(value, rules), "incomplete": incomplete, "stale": stale}


def as_saved(value):
    """The same, but with numbers of 2 decimals instead of fractions."""
    if isinstance(value, dict):
        return {key: as_saved(item) for key, item in value.items()}
    if isinstance(value, list):
        return [as_saved(item) for item in value]
    if isinstance(value, Fraction):
        return round(float(value), 2)
    return value


# --- daily figures ---


def make_figures(records: dict[str, list[dict] | None], now: datetime, rules: dict) -> dict:
    """What the pages and reports show, also from stale sources. A group without any data is None."""
    figures = {}
    for group, source in (
        ("incidents", "icm"),
        ("slos", "slo"),
        ("requests", "ado"),
        ("actions", "s360"),
        ("vulnerabilities", "governance"),
        ("web", "web"),
    ):
        found = records.get(source)
        figures[group] = None if found is None else FIGURES[group](found, now, rules)
    return figures


def incident_figures(records: list[dict], now: datetime, rules: dict) -> dict:
    counted = counted_incidents(records, now)
    minutes = median_minutes(counted)
    causes = Counter(incident["cause"] for incident in counted if incident["cause"])
    repeats = [{"cause": cause, "count": count} for cause, count in causes.items() if count > 1]
    figures = {f"sev{severity}": 0 for severity in rules["incidents"]["points"]}
    for incident in counted:
        if f"sev{incident['severity']}" in figures:
            figures[f"sev{incident['severity']}"] += 1
    return {
        **figures,
        "open": sum(incident["mitigated_at"] is None for incident in counted),
        "minutes_to_mitigate": None if minutes is None else round_score(minutes),
        "repeats": sorted(repeats, key=lambda repeat: (-repeat["count"], repeat["cause"])),
    }


def slo_figures(records: list[dict], now: datetime, rules: dict) -> list[dict]:
    figures = []
    for slo_id, days in slo_days(records, now).items():
        left, is_shrinking = error_budget(days, now)
        target = 100 * Fraction(days[-1]["target"])
        name = days[-1]["name"]
        figures.append({"slo_id": slo_id, "name": name, "target": target, "left": left, "shrinking": is_shrinking})
    return figures


def request_figures(records: list[dict], now: datetime, rules: dict) -> dict:
    still_open = [request for request in records if request["closed_at"] is None]
    closed = [r for r in records if r["closed_at"] is not None and in_last_30_days(r["closed_at"], now)]
    past_sla = [r for r in still_open if r["sla_at"] is not None and is_overdue(r["sla_at"], now)]
    closed_late = []
    for request in closed:
        if request["sla_at"] and is_overdue(request["sla_at"], datetime.fromisoformat(request["closed_at"])):
            closed_late.append(request)
    return {
        "open": len(still_open),
        "past_sla": len(past_sla),
        "older_than_90_days": len(old_requests(still_open, now, rules)),
        "closed": len(closed),
        "closed_late": len(closed_late),
    }


def action_figures(records: list[dict], now: datetime, rules: dict) -> dict:
    overdue = [action for action in records if action["due_at"] is not None and is_overdue(action["due_at"], now)]
    high = [action for action in overdue if action["severity"] in ("high", "critical")]
    return {"open": len(records), "overdue": len(overdue), "overdue_high": len(high)}


def vulnerability_figures(records: list[dict], now: datetime, rules: dict) -> dict:
    by_severity = Counter(record["severity"] for record in records)
    overdue = [record for record in records if record["fix_by"] is not None and is_overdue(record["fix_by"], now)]
    figures = {severity: by_severity[severity] for severity in ("critical", "high", "medium", "low")}
    return {**figures, "overdue": len(overdue)}


def web_figures(records: list[dict], now: datetime, rules: dict) -> dict:
    return {severity: len(scan_ids) for severity, scan_ids in web_issues(records).items()}


FIGURES = {
    "incidents": incident_figures,
    "slos": slo_figures,
    "requests": request_figures,
    "actions": action_figures,
    "vulnerabilities": vulnerability_figures,
    "web": web_figures,
}


# --- calculating and saving ---


async def read_states() -> dict[str, dict]:
    """The state of each source that the catalog names."""
    sources = sorted({source for app in get_apps().values() for source in app.source_ids})
    states = await asyncio.gather(*(store.read_source_state(source) for source in sources))
    return dict(zip(sources, states, strict=True))


async def update_results(app_ids: list[str], now: datetime) -> None:
    """Calculate these applications again, and save their results of today.

    One call after the other: otherwise a slower one could overwrite a newer result.
    """
    if not app_ids:
        return
    async with scoring_lock:
        states = await read_states()
        plans = load_plans()
        rules = load_rules()
        limit = asyncio.Semaphore(PARALLEL)

        async def update(app_id: str) -> None:
            async with limit:
                await update_result(get_apps()[app_id], states, plans, rules, now)

        await asyncio.gather(*(update(app_id) for app_id in app_ids))


async def update_result(app: App, states: dict, plans: dict[str, Plan], rules: dict, now: datetime) -> None:
    """Calculate one application, and save its result of today."""
    known = app_statuses(app, states, plans, now)
    statuses = dict(known)
    records = {}
    for source, status in known.items():
        snapshot = None if status in ("none", "never") else await store.latest_snapshot(app.id, source, now)
        records[source] = snapshot["records"] if snapshot else None
        if status == "fresh" and snapshot is None:
            statuses[source] = "never"  # its snapshot has expired
    left_out = 0
    for state in states.values():
        left_out += sum(entry["app_id"] == app.id for entry in state["incomplete"])
    previous = await store.latest_result(app.id, now.date().isoformat())
    await store.save_result(calculate(app, records, statuses, left_out, previous, now, rules), now)
    last_statuses[app.id] = known


def changed_statuses(states: dict[str, dict], plans: dict[str, Plan], now: datetime) -> list[str]:
    """Applications whose sources have become stale or fresh since the last calculation. After a start: all."""
    changed = []
    for app in get_apps().values():
        if last_statuses.get(app.id) != app_statuses(app, states, plans, now):
            changed.append(app.id)
    return changed


# --- comparing two results ---


def compare_values(new: dict | None, old: dict | None) -> int | str | None:
    """The change between two scores, each with "value" and "rules_version"."""
    if new is None or old is None or new["value"] is None or old["value"] is None:
        return None
    if new["rules_version"] != old["rules_version"]:
        return "not_comparable"
    return new["value"] - old["value"]


def lines_by_rule(score: dict) -> dict[tuple, dict]:
    """The lost points of a score by part and rule."""
    return {(part["name"], line["rule"]): line for part in score["parts"] for line in part["lost"]}


def explain_change(new_score: dict, old_score: dict) -> list[dict]:
    """Which reasons came, went or changed, the biggest first. Negative points mean that the score got worse."""
    new_lines = lines_by_rule(new_score)
    old_lines = lines_by_rule(old_score)
    changes = []
    for key in sorted({*new_lines, *old_lines}):
        new_points = new_lines[key]["points"] if key in new_lines else 0
        old_points = old_lines[key]["points"] if key in old_lines else 0
        points = round(old_points - new_points, 2)
        if points == 0:
            continue
        if key not in old_lines:
            kind = "new"
        elif key not in new_lines:
            kind = "gone"
        else:
            kind = "more" if points < 0 else "less"
        reason = (new_lines.get(key) or old_lines[key])["reason"]
        changes.append({"rule": key[1], "reason": reason, "points": points, "kind": kind})
    return sorted(changes, key=lambda change: -abs(change["points"]))
