"""Checks the figures and the texts of the reports, when they are ready, and what they cost.

python -m evals.reports            costs under 2 US dollars: it asks the model and the judge
python -m evals.reports --free     only the figures

It uses the database in memory. Each case collects only the few days that its report needs.
"""

import argparse
import asyncio
import copy
import json
import logging
import sys
import time
from datetime import datetime, timedelta

from appvitals import collect, facts, reports, scoring, store, views
from appvitals.catalog import get_apps
from appvitals.clients import Usage, add_usage, ask, close_all, cost_of, judge
from appvitals.config import DATA_DIR, SOURCES
from appvitals.facts import Period, read_period
from appvitals.prompts import JUDGE_PROMPT
from appvitals.rules import load_rules
from pydantic import BaseModel
from simulated import servers

from evals import expected
from evals.collecting import FIRST_DAY, collect_at, moment_of, start_empty
from evals.results import Results

CASES = json.loads((DATA_DIR / "_eval" / "report_cases.json").read_text(encoding="utf-8"))["cases"]
SCORE_NAMES = ("reliability", "sla", "security", "web")
DAY = expected.DAY
WEEKS_PER_MONTH = 4.4
MOST_COST = 5  # US dollars in a month
READY_HOUR = 8  # UTC
SAME_TIME = 6  # requests to the models
FIRST_WATCHED = 50  # the day on which the scripted clock starts, a Monday


class Sentence(BaseModel):
    """The judge's opinion on one sentence."""

    sentence: str
    supported: bool
    reason: str


class Verdict(BaseModel):
    """The answer of the judge."""

    sentences: list[Sentence]


# --- the cases ---


def change_story(changes: dict) -> dict:
    """A copy of the story with the small changes of a case."""
    story = copy.deepcopy(servers.read_story())
    removed = changes.get("remove_incidents", [])
    story["incidents"] = [item for item in story["incidents"] if str(item["incident_id"]) not in removed]
    return story


async def collect_days(days: list[int], rules_from: int | None) -> None:
    """Collect and score these days. From the day `rules_from`, the rules have the next version."""
    await start_empty()
    app_ids = [entry["id"] for entry in expected.CATALOG]
    for day in days:
        version = 2 if rules_from and day >= rules_from else 1
        scoring.load_rules = lambda version=version: {**load_rules(), "version": version}
        moment = moment_of(day)
        for source in SOURCES:
            await collect_at(source, moment)
            waiting = (await store.read_source_state(source))["waiting"]
            if waiting:
                await collect.decide(source, waiting["collection"], accept=False, now=moment)
        await scoring.update_results(app_ids, moment)


async def prepare_case(case: dict, results: dict[str, list]) -> dict:
    """The facts of a case. Adds what is wrong with them to `results`."""
    changes = case["changes"]
    original = servers.read_story
    story = change_story(changes)
    servers.read_story = lambda: story
    expected.STORY = story
    try:
        await collect_days(changes["days"], changes.get("rules_from_day"))
        period = read_period(case["period"])
        found = await reports.collect_facts(period, case["organization"])
        compare_figures(case, found, results["figures"])
        check_content(case, found, results["content"])
        if changes["days"] == [84, 91]:
            await compare_pages(results["pages"])
    finally:
        servers.read_story = original
        expected.STORY = original()
        scoring.load_rules = load_rules
    return {"name": case["name"], "period": period, "facts": found}


# --- expected figures of a report ---


def day_number(period: Period) -> int:
    """The last day of the period in the story."""
    return (period.end - FIRST_DAY).days


def expected_change(new: dict, old: dict | None, name: str, rules_changed: bool):
    """The change of a score or of the overall health."""

    def value_of(result: dict):
        return result["overall"] if name == "overall" else result["scores"][name]["value"]

    if old is None or value_of(new) is None or value_of(old) is None:
        return None
    return "not_comparable" if rules_changed else value_of(new) - value_of(old)


def expected_report(case: dict) -> dict:
    """The figures of a report, calculated only from the story."""
    period = read_period(case["period"])
    days = case["changes"]["days"]
    end = day_number(period)
    start = (
        end - 7 if period.kind == "weekly" else (datetime.fromisoformat(f"{case['period']}-01T00Z") - FIRST_DAY).days
    )
    last = max(day for day in days if day <= end)
    earlier = [day for day in days if day <= start]
    before = max(earlier) if earlier else None
    rules_from = case["changes"].get("rules_from_day")
    rules_changed = bool(rules_from and before is not None and before < rules_from <= last)

    entries = [entry for entry in expected.CATALOG if case["organization"] in (None, entry["organization"])]
    history = {entry["id"]: expected.expected_history(entry, days) for entry in entries}
    values = {}
    for app_id, results in history.items():
        old = results.get(before)
        for name in ("overall", *SCORE_NAMES):
            value = results[last]["overall"] if name == "overall" else results[last]["scores"][name]["value"]
            values[f"{app_id} {name}"] = (value, expected_change(results[last], old, name, rules_changed))
        for name in SCORE_NAMES:
            values[f"{app_id} {name} state"] = results[last]["scores"][name]["state"]
    if period.kind == "weekly":
        return values | expected_week(entries, last, end)
    return values | expected_month(entries, history, [day for day in days if start < day <= end], last)


def expected_week(entries: list[dict], last: int, end: int) -> dict:
    """New incidents and what is due soon."""
    incidents, due, vulnerabilities = {}, set(), {}
    for entry in entries:
        ids = entry["source_ids"]
        for incident in expected.incidents_of(ids["icm"], last) if ids["icm"] != "none" else []:
            if incident["sev"] <= 2 and incident["created"] >= (end - 7) * DAY:
                incidents[str(incident["incident_id"])] = (entry["id"], incident["sev"], incident["minutes"])
        for request in expected.requests_of(ids["ado"], last)[0] if ids["ado"] != "none" else []:
            if request["sla_due"] is not None and end * DAY < request["sla_due"] <= (end + 7) * DAY:
                due.add((entry["id"], str(request["id"])))
        for action in expected.actions_of(ids["s360"], last) if ids["s360"] != "none" else []:
            if action["due_day"] is not None and end < action["due_day"] <= end + 7:
                due.add((entry["id"], action["item_id"]))
        alerts = expected.alerts_of(ids["governance"], last) if ids["governance"] != "none" else []
        count = sum(alert["deadline_day"] is not None and end < alert["deadline_day"] <= end + 7 for alert in alerts)
        if count:
            vulnerabilities[entry["id"]] = count
    return {"incidents": incidents, "due_soon": due, "vulnerabilities_due": vulnerabilities}


def average(values: list) -> int | None:
    """The rounded average of the values that exist."""
    known = [value for value in values if value is not None]
    return expected.half_up(expected.Fraction(sum(known), len(known))) if known else None


def expected_month(entries: list[dict], history: dict, days: list[int], last: int) -> dict:
    """The trend, the organizations and the repeat incidents."""
    found = {"trend": {}}
    for day in days:
        overalls = [results[day]["overall"] for results in history.values()]
        colors = [expected.color(value) for value in overalls]
        counts = [colors.count(color) for color in ("green", "amber", "red", None)]
        found["trend"][moment_of(day).date().isoformat()] = (average(overalls), *counts)
    for name in {entry["organization"] for entry in entries}:
        own = [history[entry["id"]][last] for entry in entries if entry["organization"] == name]
        actions = [result["figures"]["actions"] for result in own if result["figures"]["actions"]]
        alerts = [result["figures"]["vulnerabilities"] for result in own if result["figures"]["vulnerabilities"]]
        web = [sum(result["figures"]["web"].values()) for result in own if result["figures"]["web"]]
        found[f"organization {name}"] = {
            "average": average([result["overall"] for result in own]),
            "actions_open": sum(figures["open"] for figures in actions),
            "actions_overdue": sum(figures["overdue"] for figures in actions),
            "critical": sum(figures["critical"] for figures in alerts),
            "vulnerabilities_overdue": sum(figures["overdue"] for figures in alerts),
            "web_issues": sum(web),
        }
    repeats = {}
    for results in history.values():
        for cause, count in (results[last]["figures"]["incidents"] or {"repeats": {}})["repeats"].items():
            repeats[cause] = repeats.get(cause, 0) + count
    return found | {"repeats": repeats}


# --- the same figures from the facts of a report ---


def figures_of(found: dict) -> dict:
    """The facts in the shape of expected_report."""
    values = {}
    for app in found["apps"]:
        for name, score in app["scores"].items():
            values[f"{app['id']} {name}"] = (score["value"], score["change"])
            if name != "overall":
                values[f"{app['id']} {name} state"] = score["state"]
    if "incidents" in found:
        values["incidents"] = {
            item["id"]: (item["app"], item["severity"], item["minutes"]) for item in found["incidents"]
        }
        values["due_soon"] = {(item["app"], item["id"]) for item in found["due_soon"]}
        values["vulnerabilities_due"] = found["vulnerabilities_due"]
        return values
    values["trend"] = {
        day["date"]: (day["average"], day["green"], day["amber"], day["red"], day["no_data"]) for day in found["trend"]
    }
    for figures in found["organizations"]:
        values[f"organization {figures['name']}"] = {
            **{name: figures[name] for name in ("average", "actions_open", "actions_overdue", "web_issues")},
            "critical": figures["vulnerabilities"]["critical"],
            "vulnerabilities_overdue": figures["vulnerabilities"]["overdue"],
        }
    values["repeats"] = {repeat["cause"]: repeat["count"] for repeat in found["repeats"]}
    return values


def compare_figures(case: dict, found: dict, checked: list) -> None:
    """Each figure of the report with the expected one."""
    figures = figures_of(found)
    for name, value in expected_report(case).items():
        ok = figures.pop(name, "missing") == value
        checked.append({"case": case["name"], "what": name, "ok": ok})
    checked += [{"case": case["name"], "what": f"{name} is too much", "ok": False} for name in figures]


def fact_lines(found: dict) -> set[str]:
    """The facts as short lines, in which report_cases.json looks for its content."""
    lines = {f"latest result {found['moment']['latest_result']}"}
    for app in found["apps"]:
        overall = app["scores"]["overall"]
        lines.add(f"health {app['id']} {overall['value']} change {overall['change']}")
    lines |= {f"attention {app_id}" for app_id in found["attention"]}
    lines |= {f"loss {app_id}" for app_id in found["losses"]}
    lines |= {f"{state} {item['app']} {item['score']}" for state in ("stale", "no_data") for item in found[state]}
    for item in found.get("incidents", []):
        lines |= {f"incident {item['id']} sev {item['severity']}", f"title {item['title']}"}
    for item in found.get("due_soon", []):
        lines |= {f"due {item['id']}", f"title {item['title']}"}
    for app_id, count in found.get("vulnerabilities_due", {}).items():
        lines.add(f"vulnerabilities due {app_id} {count}")
    lines |= {f"rules changed {day}" for day in found.get("rules_changed_on", [])}
    lines |= {f"repeat {repeat['cause']} {repeat['count']}" for repeat in found.get("repeats", [])}
    return lines


def check_content(case: dict, found: dict, checked: list) -> None:
    """What must be in the report, and what must not be anywhere in its facts."""
    lines = fact_lines(found)
    text = "\n".join(lines) + json.dumps(found, ensure_ascii=False)
    for line in case["must_contain"]:
        checked.append({"case": case["name"], "what": line, "ok": line in lines})
    for part in case["must_not_contain"]:
        checked.append({"case": case["name"], "what": f"not: {part}", "ok": part not in text})


# --- the figures of the pages ---


async def compare_pages(checked: list) -> None:
    """Portfolio, reliability, changes, compliance and each application on day 91, compared with day 84."""
    if checked:
        return  # several cases use these days
    now = moment_of(91)
    views.clear_cache()
    history = {entry["id"]: expected.expected_history(entry, [84, 91]) for entry in expected.CATALOG}

    def compare(page: str, app_id: str, value, wanted) -> None:
        checked.append({"case": page, "what": app_id, "ok": value == wanted})

    def wanted_scores(app_id: str) -> dict:
        new, old = history[app_id][91], history[app_id][84]
        scores = {name: (new["scores"][name]["value"], expected_change(new, old, name, False)) for name in SCORE_NAMES}
        return {**scores, "overall": (new["overall"], expected_change(new, old, "overall", False))}

    def shown_scores(app: dict) -> dict:
        return {name: (score["value"], score["change"]) for name, score in app["scores"].items()}

    for app in (await views.portfolio("everyone", now))["apps"]:
        compare("portfolio", app["id"], shown_scores(app), wanted_scores(app["id"]))
        detail = await views.application(get_apps()[app["id"]], "everyone", now)
        compare("application", app["id"], shown_scores(detail), wanted_scores(app["id"]))
        trend = [day["values"]["overall"] for day in detail["trend"]]
        compare("trend", app["id"], trend, [history[app["id"]][day]["overall"] for day in (84, 91)])

    for app in (await views.reliability("everyone", now))["apps"]:
        wanted = history[app["id"]][91]["figures"]
        incidents = app["incidents"] and {
            **app["incidents"],
            "repeats": {repeat["cause"]: repeat["count"] for repeat in app["incidents"]["repeats"]},
        }
        compare("incidents", app["id"], incidents, wanted["incidents"])
        slos = app["slos"] and {slo["slo_id"]: (slo["left"], slo["shrinking"]) for slo in app["slos"]}
        compare("slos", app["id"], slos, wanted["slos"])

    changes = {app_id: wanted_scores(app_id)["overall"][1] or 0 for app_id in history}
    biggest = sorted((-abs(change) for change in changes.values() if change), key=int)[:10]
    shown = (await views.changes("everyone", now))["apps"]
    compare("changes", "the 10 biggest", [-abs(app["change"]) for app in shown], biggest)
    for app in shown:
        compare("changes", app["id"], app["change"], changes[app["id"]])

    compliance = await views.compliance("everyone", now)
    for entry in expected.CATALOG:
        app_id, ids = entry["id"], entry["source_ids"]
        wanted = history[app_id][91]["figures"]["vulnerabilities"]
        compare("vulnerabilities", app_id, compliance["vulnerability_counts"][app_id], wanted)
        minute = expected.minute_of(91)
        actions = expected.actions_of(ids["s360"], 91) if ids["s360"] != "none" else []
        urgent = [item for item in actions if item["due_day"] and item["due_day"] * DAY <= minute + 7 * DAY]
        rows = [item["record"] for item in compliance["actions"] if item["app"] == app_id]
        compare("actions", app_id, sorted(rows), sorted(item["item_id"] for item in urgent))
        issues = len(expected.issues_of(ids["web"], 91)) if ids["web"] != "none" else 0
        compare("web issues", app_id, sum(item["app"] == app_id for item in compliance["web"]), issues)


# --- the texts ---


async def write_and_judge(case: dict, limit: asyncio.Semaphore) -> dict:
    """Write the texts of a case and let the judge check them."""
    async with limit:
        started = time.monotonic()
        texts, usage = await reports.write_texts(case["period"], case["facts"])
        seconds = time.monotonic() - started
    blocks = facts.make_blocks(case["period"], case["facts"])

    async def check(key: str, text: str) -> tuple[str, Verdict, Usage]:
        material = facts.write_material(case["period"], {key: blocks[key]}, True, {})
        try:
            async with limit:
                question = f"FACTS\n{material}\n\nTHE TEXT TO CHECK\n{text}"
                verdict, used = await ask(judge, Verdict, JUDGE_PROMPT, question)
        except Exception as error:  # noqa: BLE001 - one text must not end a paid run. It counts as not supported
            reason = f"The judge failed: {type(error).__name__}"
            return key, Verdict(sentences=[Sentence(sentence=text, supported=False, reason=reason)]), Usage()
        return key, verdict, used

    checked = await asyncio.gather(*(check(key, text) for key, text in texts.items() if text))
    sentences = [
        {"case": case["name"], "text": key, **sentence.model_dump()}
        for key, verdict, _ in checked
        for sentence in verdict.sentences
    ]
    return {
        "name": case["name"],
        "kind": case["period"].kind,
        "texts": texts,
        "sentences": sentences,
        "usage": usage,
        "judge_usage": add_usage(*(used for _, _, used in checked)),
        "seconds": seconds,
    }


async def check_texts(results: Results, cases: list[dict]) -> list[dict]:
    """The share of supported sentences, and the texts that were left out."""
    limit = asyncio.Semaphore(SAME_TIME)
    written = await asyncio.gather(*(write_and_judge(case, limit) for case in cases))
    sentences = [sentence for case in written for sentence in case["sentences"]]
    wrong = [sentence for sentence in sentences if not sentence["supported"]]
    results.add("Sentences that the facts support", len(sentences), wrong, target=95)
    texts = [text for case in written for text in case["texts"].values()]
    print(f"        Left out: {texts.count(None)} of {len(texts)} texts")
    results.save_text("reports_texts", [{"name": case["name"], "texts": case["texts"]} for case in written])
    return written


def check_cost(results: Results, written: list[dict]) -> None:
    """The cost of a month: 4.4 weeks with a report for each organization, and one monthly report."""
    organizations = len({entry["organization"] for entry in expected.CATALOG})
    weekly = [cost_of(case["usage"]) for case in written if case["kind"] == "weekly"]
    monthly = [cost_of(case["usage"]) for case in written if case["kind"] == "monthly"]
    a_week = sum(weekly) / len(weekly) * organizations
    a_month = a_week * WEEKS_PER_MONTH + sum(monthly) / len(monthly)
    this_run = sum(cost_of(case["usage"]) + cost_of(case["judge_usage"]) for case in written)
    print(f"        A month costs {a_month:.2f} US dollars. This run: about {this_run:.2f}")
    results.add(f"A month under {MOST_COST} US dollars", 1, [] if a_month < MOST_COST else [a_month])


# --- on time ---


def never_off(hour: datetime) -> bool:
    """The program always runs."""
    return False


def off_until_six(hour: datetime) -> bool:
    """The program is started on Mondays at 06:00."""
    return hour.weekday() == 0 and hour.hour < 6


def off_on_mondays(hour: datetime) -> bool:
    """The program is started on Tuesdays."""
    return hour.weekday() == 0


async def follow_clock(is_off, seconds: float) -> dict[str, datetime]:
    """When each report would be ready. The reports of one hour are ready together, after `seconds`."""
    ready = {}

    async def create_report(period: Period, organization: str | None, now: datetime) -> None:
        name = reports.name_of(period.kind, organization)
        await store.create_report({"id": f"{name}_v1", "period": period.id, "kind": period.kind})
        ready[f"{period.id} {name}"] = now + timedelta(seconds=seconds)

    original = reports.create_report
    reports.create_report = create_report
    try:
        await start_empty()
        hour = moment_of(FIRST_WATCHED, 0)
        while hour < moment_of(FIRST_WATCHED + 6 * 7, 0):
            if not is_off(hour):
                store.now = lambda hour=hour: hour
                await store.take_lock()
                await reports.write_due_reports(hour)
            hour += timedelta(hours=1)
    finally:
        reports.create_report = original
    return ready


async def check_on_time(results: Results, seconds: float) -> None:
    """Six weeks with a scripted clock. A set of reports takes `seconds`. No model is asked."""
    print(f"        One set of reports takes about {seconds:.0f} seconds")
    for title, is_off, limit in (
        ("always on", never_off, timedelta(hours=READY_HOUR)),
        ("started at 06:00", off_until_six, timedelta(hours=READY_HOUR)),
        ("started on Tuesday", off_on_mondays, timedelta(days=1, hours=1)),  # in the first hour after the start
    ):
        ready = await follow_clock(is_off, seconds)
        count = 0
        late = []
        for name, moment in ready.items():
            due = read_period(name.split()[0]).due
            if due < moment_of(FIRST_WATCHED, 0):
                continue  # the first start also writes the last reports before it
            count += 1
            if moment >= due.replace(hour=0) + limit:
                late.append(f"{name}: {moment:%Y-%m-%d %H:%M}")
        results.add(f"Reports ready on time, {title}", count, late)


# --- all measures ---


def add_checks(results: Results, name: str, checked: list[dict]) -> None:
    """One measure from a list of checks."""
    results.add(name, len(checked), [check for check in checked if not check["ok"]])


async def run(free: bool) -> bool:
    """All measures of this part."""
    logging.disable(logging.INFO)
    results = Results("reports")
    checked = {"figures": [], "content": [], "pages": []}
    cases = [await prepare_case(case, checked) for case in CASES]
    add_checks(results, "Figures of the reports", checked["figures"])
    add_checks(results, "Content of the 12 cases", checked["content"])
    add_checks(results, "Figures on the pages", checked["pages"])
    if free:
        await check_on_time(results, 600)
    else:
        written = await check_texts(results, cases)
        check_cost(results, written)
        organizations = len({entry["organization"] for entry in expected.CATALOG})
        slowest = max(case["seconds"] for case in written)
        await check_on_time(results, slowest * (organizations + 1))  # one after the other, and a monthly one
    await close_all()
    return results.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluation of the reports")
    parser.add_argument("--free", action="store_true", help="without the model and the judge")
    sys.exit(0 if asyncio.run(run(parser.parse_args().free)) else 1)
