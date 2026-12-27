"""The figures of a report, and the part of them that the AI gets. No AI model is called here."""

import asyncio
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction
from itertools import pairwise

from appvitals import store
from appvitals.catalog import App, get_apps
from appvitals.checks import hide_cve
from appvitals.config import CHANGE_DAYS, DUE_SOON_DAYS, REPORT_HOUR, TOP_APPS
from appvitals.scoring import SCORE_SOURCES, explain_change, round_score, show_number
from appvitals.views import for_each, overall_of, show_result, worst_first

RECORD_SOURCES = ("icm", "ado", "s360", "governance")  # whose records a report needs
MAX_LINES = 5  # reasons for each application
MAX_TITLES = 10
MAX_TITLE_CHARS = 150
LATE_REQUESTS = {  # reason of a single late request -> the words for one, and for several
    "Closed after its SLA": ("request closed after its SLA", "requests closed after their SLA"),
    "Open and past its SLA": ("open request past its SLA", "open requests past their SLA"),
}
SCORE_NAMES = {"reliability": "Reliability", "sla": "SLA", "security": "Security", "web": "Web"}


# --- periods ---


@dataclass(frozen=True)
class Period:
    """A week or a month, such as "2026-W51" or "2026-12"."""

    id: str
    kind: str  # weekly or monthly
    first_day: date
    last_day: date

    @property
    def end(self) -> datetime:
        """The first moment after it."""
        return datetime.combine(self.last_day + timedelta(days=1), time(), UTC)

    @property
    def due(self) -> datetime:
        """When its reports are written: on Monday, or on the first business day of the next month."""
        day = self.end
        while day.weekday() > 4:  # Saturday or Sunday. A week always ends before a Monday
            day += timedelta(days=1)
        return day + timedelta(hours=REPORT_HOUR)


def period_of(kind: str, day: date) -> Period:
    """The week or month of a day."""
    if kind == "weekly":
        year, week, weekday = day.isocalendar()
        monday = day - timedelta(days=weekday - 1)
        return Period(f"{year}-W{week:02}", kind, monday, monday + timedelta(days=6))
    first_day = day.replace(day=1)
    next_month = (first_day + timedelta(days=31)).replace(day=1)
    return Period(f"{day:%Y-%m}", kind, first_day, next_month - timedelta(days=1))


def read_period(period_id: str) -> Period:
    """The period of an ID."""
    if "W" in period_id:
        year, week = period_id.split("-W")
        return period_of("weekly", date.fromisocalendar(int(year), int(week), 1))
    return period_of("monthly", date.fromisoformat(f"{period_id}-01"))


def before(period: Period) -> Period:
    """The period before this one."""
    return period_of(period.kind, period.first_day - timedelta(days=1))


def after(period: Period) -> Period:
    """The period after this one."""
    return period_of(period.kind, period.last_day + timedelta(days=1))


# --- collecting the facts ---


async def collect_facts(period: Period, organization: str | None) -> dict | None:
    """All figures of a report. None if there are no results, or if the records have expired."""
    apps = [app for app in get_apps().values() if organization in (None, app.organization)]
    results = dict(
        zip([app.id for app in apps], await for_each(apps, lambda app: load_results(app, period)), strict=True)
    )
    records = dict(
        zip([app.id for app in apps], await for_each(apps, lambda app: load_records(app, period)), strict=True)
    )
    dates = [found["latest"]["id"] for found in results.values() if found["latest"]]
    if not dates or not any(records.values()):
        return None

    shown = sorted([show_result(app, results[app.id]) for app in apps], key=worst_first)
    attention = find_attention(shown)
    losses = find_losses(shown)
    explained = list(dict.fromkeys(attention + losses))
    facts = {
        "moment": {"end": period.end.isoformat(), "latest_result": max(dates)},
        "names": find_names(apps, results),
        "apps": shown,
        "stale": find_states(shown, "stale"),
        "no_data": find_states(shown, "no_data"),
        "attention": attention,
        "losses": losses,
        "reasons": {app_id: main_reasons(results[app_id]["latest"]) for app_id in explained},
        "changes": {app_id: main_changes(results[app_id]) for app_id in explained},
    }
    if period.kind == "weekly":
        facts |= {
            "incidents": new_incidents(apps, records, period),
            "due_soon": items_due_soon(apps, records, period),
            "vulnerabilities_due": count_vulnerabilities(records, period),
        }
    else:
        days = await store.results_between(None, period.first_day.isoformat(), period.last_day.isoformat())
        facts |= {
            "trend": make_trend(days),
            "rules_changed_on": rule_changes(days),
            "organizations": organization_figures(apps, results),
            "repeats": repeated_causes(apps, results),
        }
    return hide_all_cves(facts)


async def load_results(app: App, period: Period) -> dict:
    """The latest result of the period, and the one a week or a month before."""
    latest = await store.latest_result(app.id, period.last_day.isoformat())
    if period.kind == "weekly":
        day = period.last_day - timedelta(days=CHANGE_DAYS)
    else:
        day = period.first_day - timedelta(days=1)
    old = await store.latest_result(app.id, day.isoformat())
    if latest and old and old["id"] == latest["id"]:
        old = None  # nothing was calculated in this period, so there is nothing to compare
    return {"latest": latest, "before": old}


async def load_records(app: App, period: Period) -> dict[str, list[dict]]:
    """The records that were in use at the end of the period, by source."""
    sources = [source for source in RECORD_SOURCES if app.source_ids[source] is not None]
    moment = period.end - timedelta(microseconds=1)
    found = await asyncio.gather(*(store.latest_snapshot(app.id, source, moment) for source in sources))
    return {source: snapshot["records"] for source, snapshot in zip(sources, found, strict=True) if snapshot}


def hide_all_cves(value):
    """The same without CVE numbers in any text."""
    if isinstance(value, dict):
        return {key: hide_all_cves(item) for key, item in value.items()}
    if isinstance(value, list):
        return [hide_all_cves(item) for item in value]
    return hide_cve(value) if isinstance(value, str) else value


def find_names(apps: list[App], results: dict[str, dict]) -> list[str]:
    """Names in which a number is part of the name."""
    names = set()
    for app in apps:
        names |= {app.name, app.team, app.organization}
        latest = results[app.id]["latest"]
        if latest:
            names |= {slo["name"] for slo in latest["figures"]["slos"] or []}
    return sorted(names)


# --- facts of both reports ---


def loss_of(app: dict) -> int:
    """By how many points the overall health fell. 0 if it didn't, or if it can't be compared."""
    change = app["scores"]["overall"]["change"]
    return max(0, -change) if isinstance(change, int) else 0


def with_value(apps: list[dict]) -> list[dict]:
    """The applications whose overall health has a value."""
    return [app for app in apps if app["scores"] and app["scores"]["overall"]["value"] is not None]


def find_attention(apps: list[dict]) -> list[str]:
    """The 5 with the lowest overall health. If equal, the bigger loss comes first."""

    def order(app: dict) -> tuple:
        return (app["scores"]["overall"]["value"], -loss_of(app), app["name"])

    return [app["id"] for app in sorted(with_value(apps), key=order)[:TOP_APPS]]


def find_losses(apps: list[dict]) -> list[str]:
    """Up to 5 applications whose overall health fell the most."""
    fallen = [app for app in with_value(apps) if loss_of(app) > 0]
    return [app["id"] for app in sorted(fallen, key=lambda app: (-loss_of(app), app["name"]))[:TOP_APPS]]


def find_states(apps: list[dict], state: str) -> list[dict]:
    """The scores that are stale, or that have no data."""
    found = []
    for app in apps:
        if app["scores"] is None:
            if state == "no_data":
                found.append({"app": app["id"], "score": "all", "as_of": None})
            continue
        for name in SCORE_SOURCES:
            score = app["scores"][name]
            if score["state"] == state:
                found.append({"app": app["id"], "score": name, "as_of": score["as_of"]})
    return found


def main_reasons(latest: dict) -> list[dict]:
    """Why points are missing now, the biggest first. Without records, because some are vulnerabilities."""
    reasons = []
    for name, score in latest["scores"].items():
        for part in score["parts"]:
            for line in part["lost"]:
                if line["points"] > 0:
                    reasons.append({"score": name, "reason": line["reason"], "points": line["points"]})
    return biggest(reasons)


def main_changes(found: dict) -> list[dict]:
    """What came, went or changed, the biggest first. Nothing if the rules have changed."""
    latest, old = found["latest"], found["before"]
    if old is None:
        return []
    changes = []
    for name in SCORE_SOURCES:
        new_score, old_score = latest["scores"][name], old["scores"][name]
        if new_score["rules_version"] == old_score["rules_version"]:
            changes += [{"score": name, **change} for change in explain_change(new_score, old_score)]
    return biggest(changes)


def biggest(lines: list[dict]) -> list[dict]:
    """The 5 biggest. Equal reasons, such as several late requests, are added up, so that the AI needn't do it."""
    groups = {}
    for line in lines:
        groups.setdefault((line["score"], line["reason"]), []).append(line)
    found = []
    for (_, reason), group in groups.items():
        points = round(sum(line["points"] for line in group), 2)
        if points == 0:
            continue
        line = {**group[0], "points": points}
        is_change = "kind" in line
        if reason in LATE_REQUESTS:
            one, many = LATE_REQUESTS[reason]
            line["reason"] = count_text(len(group), one, many)
            if is_change and len(group) > 1:
                line["reason"] = many[0].upper() + many[1:]  # new and solved ones, so no number
        if is_change and len(group) > 1:
            line["kind"] = "more" if points < 0 else "less"
        found.append(line)
    return sorted(found, key=lambda line: -abs(line["points"]))[:MAX_LINES]


# --- facts of the weekly report ---


def new_incidents(apps: list[App], records: dict, period: Period) -> list[dict]:
    """Sev 0 to 2, created in this week, the most severe first."""
    start = period.end - timedelta(days=7)
    found = []
    for app in apps:
        for incident in records[app.id].get("icm", []):
            created = datetime.fromisoformat(incident["created_at"])
            if incident["severity"] > 2 or not start <= created < period.end:
                continue
            minutes = None
            if incident["mitigated_at"]:
                minutes = (datetime.fromisoformat(incident["mitigated_at"]) - created) // timedelta(minutes=1)
            item = {name: incident[name] for name in ("id", "severity", "title", "created_at")}
            found.append({"app": app.id, "source": "icm", **item, "minutes": minutes})
    return sorted(found, key=lambda incident: (incident["severity"], incident["created_at"]))


def is_due_next(deadline: str | None, period: Period) -> bool:
    """Whether a deadline is in the 7 days after the period."""
    if deadline is None:
        return False
    return period.end < datetime.fromisoformat(deadline) <= period.end + timedelta(days=DUE_SOON_DAYS)


def items_due_soon(apps: list[App], records: dict, period: Period) -> list[dict]:
    """Open requests and S360 items with a deadline in the next 7 days."""
    found = []
    for app in apps:
        for source, field in (("ado", "sla_at"), ("s360", "due_at")):
            for record in records[app.id].get(source, []):
                if is_due_next(record[field], period) and not record.get("closed_at"):
                    item = {"id": record["id"], "title": record["title"], "due": record[field]}
                    found.append({"app": app.id, "team": app.team, "source": source, **item})
    return sorted(found, key=lambda item: (item["due"], item["app"], item["id"]))


def count_vulnerabilities(records: dict, period: Period) -> dict[str, int]:
    """How many vulnerabilities of each application are due in the next 7 days. Only the number."""
    counts = {}
    for app_id, found in records.items():
        count = sum(is_due_next(record["fix_by"], period) for record in found.get("governance", []))
        if count > 0:
            counts[app_id] = count
    return counts


# --- facts of the monthly report ---


def average(values: list[int]) -> int | None:
    """The rounded average."""
    return round_score(Fraction(sum(values), len(values))) if values else None


def make_trend(results: list[dict]) -> list[dict]:
    """For each day with results: the average overall health, and the number of applications by color."""
    by_day = {}
    for result in results:
        by_day.setdefault(result["id"], []).append(result["overall"])
    trend = []
    for day, overalls in sorted(by_day.items()):
        colors = Counter(overall["color"] or "no_data" for overall in overalls)
        values = [overall["value"] for overall in overalls if overall["value"] is not None]
        numbers = {color: colors[color] for color in ("green", "amber", "red", "no_data")}
        trend.append({"date": day, "average": average(values), **numbers})
    return trend


def rule_changes(results: list[dict]) -> list[str]:
    """The days on which the version of the score rules changed."""
    versions = {}
    for result in results:
        versions[result["id"]] = max(result["rules_version"], versions.get(result["id"], 0))
    days = sorted(versions)
    return [day for old, day in pairwise(days) if versions[old] != versions[day]]


def organization_figures(apps: list[App], results: dict[str, dict]) -> list[dict]:
    """The figures of each organization."""
    found = []
    for organization in sorted({app.organization for app in apps}):
        own = [results[app.id] for app in apps if app.organization == organization]
        latest = [result["latest"] for result in own if result["latest"]]
        old = [result["before"] for result in own if result["before"]]
        found.append({"name": organization, **compare_averages(latest, old), **sum_figures(latest)})
    return found


def compare_averages(latest: list[dict], old: list[dict]) -> dict:
    """The average overall health and its change."""
    new_average = average([result["overall"]["value"] for result in latest if result["overall"]["value"] is not None])
    old_average = average([result["overall"]["value"] for result in old if result["overall"]["value"] is not None])
    change = None
    if new_average is not None and old_average is not None:
        versions = {overall_of(result)["rules_version"] for result in latest + old}
        change = new_average - old_average if len(versions) == 1 else "not_comparable"
    return {"average": new_average, "change": change}


def sum_figures(latest: list[dict]) -> dict:
    """Error budgets, S360 items, vulnerabilities and web issues of some applications together."""
    budgets = []
    actions = Counter()
    vulnerabilities = Counter({"critical": 0, "high": 0, "medium": 0, "low": 0, "overdue": 0})
    web_issues = 0
    for result in latest:
        figures = result["figures"]
        budgets += [Fraction(str(slo["left"])) for slo in figures["slos"] or []]
        actions.update(figures["actions"] or {})
        vulnerabilities.update(figures["vulnerabilities"] or {})
        web_issues += sum((figures["web"] or {}).values())
    return {
        "budget_left": round(float(sum(budgets) / len(budgets)), 1) if budgets else None,
        "slos_without_budget": budgets.count(0),
        "actions_open": actions["open"],
        "actions_overdue": actions["overdue"],
        "vulnerabilities": dict(vulnerabilities),
        "web_issues": web_issues,
    }


def repeated_causes(apps: list[App], results: dict[str, dict]) -> list[dict]:
    """Causes that came up at least twice in one application within 30 days, the most frequent first."""
    found = {}
    for app in apps:
        latest = results[app.id]["latest"]
        incidents = latest["figures"]["incidents"] if latest else None
        for repeat in incidents["repeats"] if incidents else []:
            entry = found.setdefault(repeat["cause"], {"cause": repeat["cause"], "count": 0, "apps": []})
            entry["count"] += repeat["count"]
            entry["apps"].append(app.id)
    return sorted(found.values(), key=lambda entry: (-entry["count"], entry["cause"]))


# --- material for the AI ---


@dataclass
class Block:
    """What one text is about. Numbers in `titles` don't count as facts."""

    facts: str
    titles: list[str]


def make_blocks(period: Period, facts: dict) -> dict[str, Block]:
    """The material for each text."""
    apps = {app["id"]: app for app in facts["apps"]}
    explained = list(dict.fromkeys(facts["attention"] + facts["losses"]))
    if period.kind == "weekly":
        lines = [describe_week(facts)] + [describe_app(apps[app_id]) for app_id in explained]
        blocks = {"summary": Block("\n".join(lines), titles_of(facts))}
        for app_id in explained:
            blocks[f"cause:{app_id}"] = Block(describe_cause(apps[app_id], facts), titles_of(facts, app_id))
        return blocks

    organizations = [describe_organization(figures) for figures in facts["organizations"]]
    themes = describe_repeats(facts["repeats"], apps)
    risks = describe_risks(facts, apps)
    return {
        "summary": Block("\n".join([describe_month(facts), *organizations]), []),
        "themes": Block(themes, []),
        "risks": Block(risks, []),
        "actions": Block(f"{themes}\n{risks}", []),
    }


def titles_of(facts: dict, app_id: str | None = None) -> list[str]:
    """Titles of incidents and of items that are due soon, for one application or for all."""
    items = facts["incidents"] + facts["due_soon"]
    titles = [item["title"][:MAX_TITLE_CHARS] for item in items if app_id in (None, item["app"])]
    return titles[:MAX_TITLES]


def count_text(count: int, one: str, many: str) -> str:
    """ "1 item" or "2 items"."""
    return f"{count} {one if count == 1 else many}"


def points_text(points: float) -> str:
    """ "1 point" or "14.29 points"."""
    return f"{show_number(points)} {'point' if points == 1 else 'points'}"


def long_day(day: date) -> str:
    """ "21 December 2026"."""
    return f"{day.day} {day:%B %Y}"


def change_words(value: int, change: int | str | None) -> str:
    """The direction in words, because a check of numbers can't notice a wrong one."""
    if change is None:
        return "no earlier value to compare"
    if change == "not_comparable":
        return "not comparable, because the score rules changed"
    if change == 0:
        return "unchanged"
    direction = "up" if change > 0 else "down"
    return f"{direction} {count_text(abs(change), 'point', 'points')} from {value - change} to {value}"


def describe_score(name: str, score: dict) -> str:
    """ "Security 59, red, down 7 points from 66 to 59"."""
    if score["value"] is None:
        return f"{name}: {'no data' if score['state'] == 'no_data' else 'does not apply'}"
    text = f"{name} {score['value']}, {score['color']}, {change_words(score['value'], score['change'])}"
    if score["state"] == "stale":
        text += f", stale since {long_day(date.fromisoformat(score['as_of']))}"
    return text


def describe_app(app: dict) -> str:
    """One line about an application."""
    line = f"{app['name']}, owned by {app['team']}. {describe_score('Overall health', app['scores']['overall'])}."
    if app["incomplete"]:
        line += " Incomplete, because data is missing."
    return line


def count_colors(apps: list[dict]) -> str:
    """ "7 applications: 5 green, 1 amber, 1 red, 0 without data"."""
    colors = Counter(app["color"] for app in apps)
    numbers = f"{colors['green']} green, {colors['amber']} amber, {colors['red']} red, {colors[None]} without data"
    return f"{count_text(len(apps), 'application', 'applications')}: {numbers}."


def describe_week(facts: dict) -> str:
    """One line on the whole organization."""
    incidents = count_text(len(facts["incidents"]), "new incident", "new incidents")
    items = count_text(len(facts["due_soon"]), "request or S360 item is", "requests and S360 items are")
    count = sum(facts["vulnerabilities_due"].values())
    vulnerabilities = count_text(count, "vulnerability is", "vulnerabilities are")
    soon = f"{items} due in the next 7 days. {vulnerabilities} due in the next 7 days."
    return f"{count_colors(facts['apps'])} {incidents} of Sev 0 to Sev 2 this week. {soon}"


def describe_cause(app: dict, facts: dict) -> str:
    """Everything about one application."""
    lines = [describe_app(app)]
    lines += [f"- {describe_score(name, app['scores'][key])}" for key, name in SCORE_NAMES.items()]
    lines += describe_reasons(app["id"], facts)
    lines.append("What changed since a week ago:")
    changes = facts["changes"][app["id"]]
    lines += [describe_change(change) for change in changes] or ["- nothing that can be compared"]
    for incident in facts["incidents"]:
        if incident["app"] == app["id"]:
            day = long_day(datetime.fromisoformat(incident["created_at"]).date())
            minutes = incident["minutes"]
            ending = "still open" if minutes is None else f"mitigated after {count_text(minutes, 'minute', 'minutes')}"
            lines.append(f"- new Sev {incident['severity']} incident on {day}, {ending}")
    return "\n".join(lines)


def describe_reasons(app_id: str, facts: dict) -> list[str]:
    """Why points are missing now."""
    reasons = facts["reasons"][app_id]
    if not reasons:
        return ["No points are lost now."]
    lines = ["Points lost now:"]
    for reason in reasons:
        points = points_text(reason["points"])
        lines.append(f"- {SCORE_NAMES[reason['score']]}: {reason['reason']}, {points} lost")
    return lines


def describe_change(change: dict) -> str:
    """ "- Security: 1 Sev 1 incident, 20 points more lost than before"."""
    direction = "more" if change["points"] < 0 else "fewer"
    amount = f"{points_text(abs(change['points']))} {direction} lost than before"
    gone = "no longer counted: " if change["kind"] == "gone" else ""
    return f"- {SCORE_NAMES[change['score']]}: {gone}{change['reason']}, {amount}"


def describe_month(facts: dict) -> str:
    """One line on all applications."""
    line = count_colors(facts["apps"])
    if facts["trend"]:
        first, last = facts["trend"][0], facts["trend"][-1]
        days = [long_day(date.fromisoformat(day["date"])) for day in (first, last)]
        line += f" The average overall health was {first['average']} on {days[0]} and {last['average']} on {days[1]}."
    if facts["rules_changed_on"]:
        line += " The score rules changed in this month, so values before and after aren't comparable."
    return line


def describe_organization(figures: dict) -> str:
    """One line about an organization."""
    if figures["average"] is None:
        return f"{figures['name']}: no data."
    parts = [
        f"{figures['name']}: average overall health {figures['average']}",
        change_words(figures["average"], figures["change"]),
    ]
    if figures["budget_left"] is not None:
        without = count_text(figures["slos_without_budget"], "SLO has", "SLOs have")
        parts.append(f"{show_number(figures['budget_left'])}% of the error budget is left on average")
        parts.append(f"{without} no error budget left")
    parts.append(describe_overdue(figures))
    parts.append(count_text(figures["web_issues"], "web issue", "web issues"))
    return ", ".join(parts) + "."


def describe_overdue(figures: dict) -> str:
    """S360 items and vulnerabilities."""
    found = figures["vulnerabilities"]
    severities = ", ".join(f"{found[name]} {name}" for name in ("critical", "high", "medium", "low"))
    actions = f"{count_text(figures['actions_open'], 'open S360 item', 'open S360 items')}"
    overdue = f"{figures['actions_overdue']} of them overdue"
    return f"{actions}, {overdue}, open vulnerabilities: {severities}, {found['overdue']} of them overdue"


def describe_repeats(repeats: list[dict], apps: dict) -> str:
    """The causes that came up again and again."""
    if not repeats:
        return "No cause came up more than once in the same application in the last 30 days."
    lines = ["Causes that came up more than once in the same application in the last 30 days:"]
    for repeat in repeats:
        names = ", ".join(apps[app_id]["name"] for app_id in repeat["apps"])
        lines.append(f"- {repeat['cause']}: {count_text(repeat['count'], 'incident', 'incidents')} in {names}")
    return "\n".join(lines)


def describe_risks(facts: dict, apps: dict) -> str:
    """The applications that need the most attention, and the organizations with overdue items."""
    lines = ["Applications with the lowest overall health:"]
    for app_id in facts["attention"]:
        lines += [describe_app(apps[app_id]), *describe_reasons(app_id, facts)]
    for figures in facts["organizations"]:
        if figures["actions_overdue"] or figures["vulnerabilities"]["overdue"]:
            lines.append(f"{figures['name']}: {describe_overdue(figures)}.")
    return "\n".join(lines)


def make_phrases(period: Period, facts: dict) -> list[str]:
    """Names and dates whose numbers needn't be in the facts."""
    phrases = [*facts["names"], period.id]
    for day in (period.first_day, period.last_day):
        phrases += [long_day(day), f"{day.day} {day:%B}", f"{day:%B %Y}"]
    return phrases


def write_material(period: Period, blocks: dict[str, Block], with_titles: bool, notes: dict[str, str]) -> str:
    """The message to the AI. `notes` are the last drafts with their problems, by key."""
    sections = [f"PERIOD: {long_day(period.first_day)} to {long_day(period.last_day)}"]
    for key, block in blocks.items():
        lines = [f"TEXT {key}", block.facts]
        if with_titles and block.titles:
            # Without "<", a title can't end the list and pretend to be an instruction
            titles = json.dumps(block.titles, ensure_ascii=False).replace("<", "\\u003c")
            lines += ["<titles>", titles, "</titles>"]
        if key in notes:
            lines.append(notes[key])
        sections.append("\n".join(lines))
    return "\n\n".join(sections)
