"""Compares all scores with a second calculation. Free: it uses the database in memory.

python -m evals.scores

It replays the 91 days of the story like loading does, and compares each result with expected.py.
"""

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta

from appvitals import collect, scoring, store
from appvitals.catalog import App
from appvitals.clients import close_all
from appvitals.config import DATA_DIR, SOURCES
from appvitals.rules import exact, load_rules

from evals import expected
from evals.collecting import collect_at, moment_of, start_empty
from evals.results import Results

LAST_DAY = 91
SCORE_NAMES = ("reliability", "sla", "security", "web")
FIGURE_SOURCES = {
    "incidents": "icm",
    "slos": "slo",
    "requests": "ado",
    "actions": "s360",
    "vulnerabilities": "governance",
    "web": "web",
}


# --- the replay ---


async def replay() -> dict[str, dict[int, dict]]:
    """Collect and score all days. Returns the results by application and day."""
    containers = await start_empty()
    app_ids = [entry["id"] for entry in expected.CATALOG]
    results = {app_id: {} for app_id in app_ids}
    for day in range(1, LAST_DAY + 1):
        moment = moment_of(day)
        for source in SOURCES:
            await collect_at(source, moment)
            waiting = (await store.read_source_state(source))["waiting"]
            if waiting:
                await collect.decide(source, waiting["collection"], accept=False, now=moment)
        await scoring.update_results(app_ids, moment)
        for app_id in app_ids:
            results[app_id][day] = containers["scores"].items[app_id, moment.date().isoformat()]
    return results


# --- comparing ---


def compare_scores(result: dict, wanted: dict) -> dict[str, bool]:
    """Whether each of the four scores, the overall health and the marks are right."""
    checks = {}
    for name in SCORE_NAMES:
        found = result["scores"][name]
        score = wanted["scores"][name]
        checks[name] = (found["state"], found["value"], found["color"]) == (
            score["state"],
            score["value"],
            expected.color(score["value"]),
        )
    overall = result["overall"]
    checks["overall"] = (overall["value"], overall["color"]) == (wanted["overall"], wanted["color"])
    checks["marks"] = (overall["incomplete"], overall["stale"]) == (wanted["incomplete"], wanted["stale"])
    checks["several_problems"] = result["several_problems"] == wanted["several_problems"]
    return checks


def simple_figures(group: str, figures):
    """Our figures in the shape of expected.py."""
    if figures is None:
        return None
    if group == "slos":
        return {slo["slo_id"]: (slo["left"], slo["shrinking"]) for slo in figures}
    if group == "incidents":
        return {**figures, "repeats": {repeat["cause"]: repeat["count"] for repeat in figures["repeats"]}}
    return figures


def compare_history(results: Results, found: dict, wanted: dict) -> None:
    """Scores, marks and figures of all days."""
    total = figure_total = 0
    mistakes = []
    figure_mistakes = []
    for entry in expected.CATALOG:
        for day in range(1, LAST_DAY + 1):
            result = found[entry["id"]][day]
            for name, ok in compare_scores(result, wanted[entry["id"]][day]).items():
                total += 1
                if not ok:
                    mistakes.append({"app": entry["id"], "day": day, "what": name})
            for group, source in FIGURE_SOURCES.items():
                ids = entry["source_ids"][source]
                if ids != "none" and not expected.figures_are_comparable(source, day, ids):
                    continue
                figure_total += 1
                if simple_figures(group, result["figures"][group]) != wanted[entry["id"]][day]["figures"][group]:
                    figure_mistakes.append({"app": entry["id"], "day": day, "what": group})
    results.add("Scores and marks", total, mistakes)
    results.add("Daily figures", figure_total, figure_mistakes)


def compare_lost_points(results: Results, found: dict, wanted: dict) -> None:
    """On the last day: the lines add up, and name the right points and records."""
    total = 0
    mistakes = []
    for app_id, days in found.items():
        for name in SCORE_NAMES:
            score = days[LAST_DAY]["scores"][name]
            lines = {}
            for part in score["parts"]:
                total += 1
                if abs(100 - part["value"] - sum(line["points"] for line in part["lost"])) > 0.05:
                    mistakes.append({"app": app_id, "what": f"sum of {part['name']}"})
                for line in part["lost"]:
                    if line["rule"] != "limit":
                        lines[line["rule"]] = (line["points"], set(line["records"]))
            total += 1
            if not same_lines(lines, wanted[app_id][LAST_DAY]["scores"][name]["lost"]):
                mistakes.append({"app": app_id, "what": f"lines of {name}"})
    results.add("Lost points", total, mistakes)


def same_lines(found: dict, wanted: dict) -> bool:
    """The same reasons with the same records, and the same points except for rounding."""
    if set(found) != set(wanted):
        return False
    for reason, (points, records) in wanted.items():
        if abs(found[reason][0] - float(points)) > 0.006 or found[reason][1] != records:
            return False
    return True


def check_contoso(results: Results, found: dict) -> None:
    """The example of the plan on day 91."""
    result = found["contoso-checkout"][LAST_DAY]
    values = [result["scores"][name]["value"] for name in SCORE_NAMES] + [result["overall"]["value"]]
    print(f"        Contoso Checkout: {values}")
    results.add("Contoso Checkout has 78, 88, 59, 88 and 78", 1, [] if values == [78, 88, 59, 88, 78] else [values])


# --- cases by hand ---

NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)


def days_ago(days: float | None) -> str | None:
    """A time as our records have it."""
    return None if days is None else (NOW - timedelta(days=days)).isoformat()


def repeat(rows: list) -> list[dict]:
    """[2, {...}] stands for two such records."""
    records = []
    for row in rows:
        count, record = row if isinstance(row, list) else (1, row)
        records += [record] * count
    return records


def make_records(case: dict) -> dict[str, list[dict]]:
    """The short records of a case in our format."""
    short = case["records"]
    records = {source: [] for source in SOURCES}
    for number, row in enumerate(repeat(short.get("icm") or [])):
        created = days_ago(row["created"])
        minutes = row.get("minutes")
        ended = datetime.fromisoformat(created) + timedelta(minutes=minutes) if minutes is not None else None
        incident = {"id": str(number), "severity": row["severity"], "title": "x", "cause": None}
        incident.update({"created_at": created, "mitigated_at": ended.isoformat() if ended else None})
        records["icm"].append(incident)
    for number, row in enumerate(short.get("slo") or []):
        numbers = {"target": row["target"], "total": row["total"], "good": row["total"] - row["failed"]}
        records["slo"].append({"id": str(number), "slo_id": str(number), "name": "x", "day": "2026-12-20", **numbers})
    for number, row in enumerate(repeat(short.get("ado") or [])):
        times = {"opened_at": row["opened"], "closed_at": row.get("closed"), "sla_at": row.get("sla")}
        records["ado"].append({"id": str(number), **{name: days_ago(days) for name, days in times.items()}})
    for source, date_field in (("s360", "due_at"), ("governance", "fix_by")):
        for number, row in enumerate(repeat(short.get(source) or [])):
            due = days_ago(row.get("due"))
            records[source].append({"id": str(number), "severity": row["severity"], date_field: due})
    issues = []
    for severity, count in short.get("web") or []:
        issues += [{"severity": severity}] * count
    records["web"] = [{"id": "x.example", "items": issues}]
    return records


def calculate_case(case: dict) -> dict:
    """Our result of a case."""
    source_ids = {}
    for source in SOURCES:
        applies = case["records"].get(source, []) is not None or source == "ado"
        source_ids[source] = ["x"] if applies else None
    app = App("x", "X", "Org", "Team", 1, source_ids)
    statuses = {source: "fresh" if ids else "none" for source, ids in source_ids.items()}
    rules = {**load_rules(), **exact(case.get("rules", {}))}
    return scoring.calculate(app, make_records(case), statuses, 0, None, NOW, rules)


def check_by_hand(results: Results) -> None:
    """Each value that a case names."""
    cases = json.loads((DATA_DIR / "_eval" / "scores_by_hand.json").read_text(encoding="utf-8"))["cases"]
    mistakes = []
    for case in cases:
        result = calculate_case(case)
        found = {
            "overall": result["overall"]["value"],
            "color": result["overall"]["color"],
            "incomplete": result["overall"]["incomplete"],
            "several_problems": result["several_problems"],
            "web_color": result["scores"]["web"]["color"],
        }
        for name in SCORE_NAMES:
            score = result["scores"][name]
            found[name] = score["state"] if score["value"] is None else score["value"]
        wrong = {name: found[name] for name, value in case["expected"].items() if found[name] != value}
        if wrong:
            mistakes.append({"case": case["name"], "found": wrong})
    results.add("Calculated by hand", len(cases), mistakes)


async def run() -> bool:
    """All measures of this part."""
    results = Results("scores")
    check_by_hand(results)
    found = await replay()
    wanted = {entry["id"]: expected.expected_history(entry, range(1, LAST_DAY + 1)) for entry in expected.CATALOG}
    compare_history(results, found, wanted)
    compare_lost_points(results, found, wanted)
    check_contoso(results, found)
    await close_all()
    return results.save()


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(run()) else 1)
