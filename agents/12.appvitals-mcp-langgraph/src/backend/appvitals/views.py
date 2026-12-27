"""What each page shows. Everyone sees scores and numbers, but only the security role sees vulnerabilities."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta

from appvitals import store
from appvitals.catalog import App, get_apps
from appvitals.checks import hide_cve
from appvitals.config import CACHE_SECONDS, CHANGE_DAYS, DUE_SOON_DAYS, PARALLEL, TREND_DAYS
from appvitals.plans import load_plans, plan_status
from appvitals.scoring import SCORE_SOURCES, app_statuses, compare_values, explain_change, is_overdue, read_states

SECRET_SOURCE = "governance"  # its records are only for the security role
MOST_CHANGED = 10

cache = {}  # name -> (time, data for the security role)


# --- roles ---


def for_role(value, role: str):
    """The last step of every view: leaves out what this role may not see. Works on a copy."""
    if role == "security":
        return value
    if isinstance(value, dict):
        shown = {key: for_role(item, role) for key, item in value.items()}
        if shown.get("source") == SECRET_SOURCE and "records" in shown:
            shown["records"] = []
        return shown
    if isinstance(value, list):
        return [for_role(item, role) for item in value]
    if isinstance(value, str):
        return hide_cve(value)
    return value


def make_list(source: str, items: list[dict], role: str, count: int | None = None) -> dict:
    """A list with its number of items. For vulnerabilities, everyone gets only the number."""
    hidden = source == SECRET_SOURCE and role != "security"
    return {"count": len(items) if count is None else count, "hidden": hidden, "items": [] if hidden else items}


# --- cache ---


def clear_cache() -> None:
    """Called after each change of the data. A new dictionary, so that data still being loaded isn't kept."""
    global cache
    cache = {}


async def cached(name: str, load: Callable[[], Awaitable]):
    """Data that is younger than a minute, or loaded now. It isn't filtered yet, so roles are never mixed."""
    current = cache
    if name in current and time.monotonic() - current[name][0] < CACHE_SECONDS:
        return current[name][1]
    started = time.monotonic()
    data = await load()
    current[name] = (started, data)
    return data


async def for_each(items: list, action: Callable[..., Awaitable]) -> list:
    """Do something for each item, some at a time. The results are in the same order."""
    limit = asyncio.Semaphore(PARALLEL)

    async def run(item):
        async with limit:
            return await action(item)

    return await asyncio.gather(*(run(item) for item in items))


# --- results of all applications ---


async def load_results(now: datetime) -> dict[str, dict]:
    """For each application the latest result, and the one of 7 days before it."""

    async def load_one(app_id: str) -> dict:
        latest = await store.latest_result(app_id, now.date().isoformat())
        if latest is None:
            return {"latest": None, "before": None}
        week_ago = date.fromisoformat(latest["id"]) - timedelta(days=CHANGE_DAYS)
        return {"latest": latest, "before": await store.latest_result(app_id, week_ago.isoformat())}

    app_ids = list(get_apps())
    return dict(zip(app_ids, await for_each(app_ids, load_one), strict=True))


async def all_results(now: datetime) -> dict[str, dict]:
    """The same from the cache."""
    return await cached("results", lambda: load_results(now))


def show_app(app: App, latest: dict | None) -> dict:
    """What every list shows about an application, and what its filters need."""
    return {
        "id": app.id,
        "name": app.name,
        "organization": app.organization,
        "team": app.team,
        "tier": app.tier,
        "color": latest["overall"]["color"] if latest else None,
    }


def overall_of(result: dict | None) -> dict | None:
    """The overall health in the same shape as a score."""
    return {**result["overall"], "rules_version": result["rules_version"]} if result else None


def show_scores(latest: dict, before: dict | None) -> dict[str, dict]:
    """The five scores with their change."""
    shown = {}
    for name, score in {**latest["scores"], "overall": overall_of(latest)}.items():
        old = None
        if before:
            old = overall_of(before) if name == "overall" else before["scores"][name]
        shown[name] = {
            "state": score["state"],
            "value": score["value"],
            "color": score["color"],
            "as_of": score.get("as_of"),
            "change": compare_values(score, old),
        }
    return shown


def show_result(app: App, found: dict) -> dict:
    """An application with its scores and marks."""
    latest, before = found["latest"], found["before"]
    if latest is None:
        return {**show_app(app, latest), "date": None, "compared_with": None, "scores": None}
    return {
        **show_app(app, latest),
        "date": latest["id"],
        "compared_with": before["id"] if before else None,
        "scores": show_scores(latest, before),
        "incomplete": latest["overall"]["incomplete"],
        "stale": latest["overall"]["stale"],
        "several_problems": latest["several_problems"],
        "red_scores": sum(score["color"] == "red" for score in latest["scores"].values()),
    }


def worst_first(app: dict) -> tuple:
    """The order of applications in lists. Those without data come last."""
    value = app["scores"]["overall"]["value"] if app["scores"] else None
    return (value is None, value or 0, app["name"])


async def portfolio(role: str, now: datetime) -> dict:
    """All applications, the worst first."""
    results = await all_results(now)
    shown = [show_result(app, results[app.id]) for app in get_apps().values()]
    return for_role({"apps": sorted(shown, key=worst_first)}, role)


async def reliability(role: str, now: datetime) -> dict:
    """SLOs, incidents and the time to mitigate of all applications."""
    results = await all_results(now)
    shown = []
    for app in get_apps().values():
        latest = results[app.id]["latest"]
        if latest is None:
            continue
        shown.append(
            {
                **show_app(app, latest),
                "date": latest["id"],
                "score": show_scores(latest, None)["reliability"],
                "slos": latest["figures"]["slos"],
                "incidents": latest["figures"]["incidents"],
            }
        )
    return for_role({"apps": sorted(shown, key=lambda app: app["name"])}, role)


async def changes(role: str, now: datetime) -> dict:
    """The applications whose overall health has changed the most in 7 days, with the causes."""
    results = await all_results(now)
    shown = []
    for app in get_apps().values():
        latest, before = results[app.id]["latest"], results[app.id]["before"]
        change = compare_values(overall_of(latest), overall_of(before))
        if not isinstance(change, int) or change == 0:
            continue
        scores = []
        for name in SCORE_SOURCES:
            causes = explain_change(latest["scores"][name], before["scores"][name])
            old, new = before["scores"][name]["value"], latest["scores"][name]["value"]
            if causes or old != new:
                scores.append({"name": name, "old": old, "new": new, "causes": causes})
        shown.append(
            {
                **show_app(app, latest),
                "change": change,
                "old": before["overall"]["value"],
                "new": latest["overall"]["value"],
                "date": latest["id"],
                "compared_with": before["id"],
                "scores": scores,
            }
        )
    shown.sort(key=lambda app: (-abs(app["change"]), app["name"]))
    return for_role({"apps": shown[:MOST_CHANGED]}, role)


# --- open items ---


def open_items(kind: str, records: list[dict], now: datetime) -> list[dict]:
    """The records of a snapshot that still need work, in one shape for all sources."""
    items = []
    for record in records:
        if kind == "slo_day" or record.get("mitigated_at") or record.get("closed_at"):
            continue
        if kind == "web_scan":
            for issue in record["items"]:
                items.append(make_item(record["id"], issue, issue["first_seen"], None, now))
            continue
        since = record.get("created_at") or record.get("opened_at")
        due = record.get("sla_at") or record.get("due_at") or record.get("fix_by")
        items.append(make_item(record["id"], record, since, due, now))
    return items


def make_item(record_id: str, record: dict, since: str | None, due: str | None, now: datetime) -> dict:
    """One open item. `record` is the ID that its link needs."""
    status = None
    if due:
        soon = datetime.fromisoformat(due) <= now + timedelta(days=DUE_SOON_DAYS)
        status = "overdue" if is_overdue(due, now) else "due_soon" if soon else "later"
    item = {"record": record_id, "title": record["title"], "severity": record.get("severity"), "since": since}
    item |= {"due": due, "status": status}
    for name in ("type", "tool", "repository", "cve"):
        if name in record:
            item[name] = record[name]
    return item


def kind_of(source: str, plans: dict) -> str:
    """The kind of the records of a source. A plan with problems tells nothing."""
    return plans[source].kind if source in plans else "other"


def age_in_days(day: str, now: datetime) -> int:
    """How many days ago something was."""
    return (now.date() - date.fromisoformat(day)).days


async def load_compliance(now: datetime) -> dict:
    """Open S360 items, vulnerabilities and web issues of all applications."""
    apps = get_apps()
    wanted = []
    for app in apps.values():
        for source, kind in (("s360", "action_item"), ("governance", "vulnerability"), ("web", "web_scan")):
            if app.source_ids[source] is not None:
                wanted.append((app.id, source, kind))
    found = await for_each(wanted, lambda place: store.latest_snapshot(place[0], place[1], now))

    items = {"s360": [], "governance": [], "web": []}
    for (app_id, source, kind), snapshot in zip(wanted, found, strict=True):
        for item in open_items(kind, snapshot["records"] if snapshot else [], now):
            items[source].append({"app": app_id, "source": source, **item})
    return items


async def compliance(role: str, now: datetime) -> dict:
    """What is overdue or due soon, and the age of web issues."""
    items = await cached("compliance", lambda: load_compliance(now))
    results = await all_results(now)
    counts = {}
    for app_id, found in results.items():
        counts[app_id] = found["latest"]["figures"]["vulnerabilities"] if found["latest"] else None

    def by_due(item: dict) -> tuple:
        return (item["due"] is None, item["due"] or "", item["app"], item["record"])

    urgent = [item for item in items["s360"] if item["status"] in ("overdue", "due_soon")]
    web = [{**item, "age_days": age_in_days(item["since"], now)} for item in items["web"]]
    shown = {
        "apps": [show_app(app, results[app.id]["latest"]) for app in get_apps().values()],
        "actions": sorted(urgent, key=by_due),
        "web": sorted(web, key=lambda item: (-item["age_days"], item["app"], item["title"])),
        "vulnerabilities": make_list("governance", sorted(items["governance"], key=by_due), role),
        "vulnerability_counts": counts,
    }
    return for_role(shown, role)


# --- one application ---


async def application(app: App, role: str, now: datetime) -> dict:
    """Scores with lost points, trends, open items and sources of one application."""
    plans = load_plans()
    sources = [source for source, ids in app.source_ids.items() if ids is not None]
    first = (now.date() - timedelta(days=TREND_DAYS - 1)).isoformat()
    states, history, *found = await asyncio.gather(
        cached("states", read_states),
        store.results_between(app.id, first, now.date().isoformat()),
        *(store.latest_snapshot(app.id, source, now) for source in sources),
    )
    latest = history[-1] if history else await store.latest_result(app.id, now.date().isoformat())
    before = None
    if latest:
        week_ago = date.fromisoformat(latest["id"]) - timedelta(days=CHANGE_DAYS)
        before = await store.latest_result(app.id, week_ago.isoformat())

    statuses = app_statuses(app, states, plans, now)
    shown_sources = []
    for source, snapshot in zip(sources, found, strict=True):
        ids = [] if source == SECRET_SOURCE and role != "security" else app.source_ids[source]
        items = open_items(kind_of(source, plans), snapshot["records"] if snapshot else [], now)
        read_at = states[source]["apps"].get(app.id, {}).get("read_at")
        open_list = make_list(source, items, role)
        shown_sources.append(
            {"name": source, "ids": ids, "status": statuses[source], "read_at": read_at, "open": open_list}
        )
    shown = {
        **show_result(app, {"latest": latest, "before": before}),
        "parts": {name: score["parts"] for name, score in latest["scores"].items()} if latest else {},
        "left_out": latest["left_out"] if latest else 0,
        "trend": [show_trend_day(result) for result in history],
        "sources": shown_sources,
    }
    return for_role(shown, role)


def show_trend_day(result: dict) -> dict:
    """One day of the chart."""
    values = {name: score["value"] for name, score in result["scores"].items()}
    values["overall"] = result["overall"]["value"]
    return {"date": result["id"], "rules_version": result["rules_version"], "values": values}


async def record(app: App, source: str, record_id: str, role: str) -> dict | None:
    """All fields of one record. None if it is no longer kept. The caller checks who may see it."""
    snapshot = await store.find_record(app.id, source, record_id)
    if snapshot is None:
        return None
    found = next(row for row in snapshot["records"] if row["id"] == record_id)
    shown = {"app": app.name, "source": source, "collected_at": snapshot["collected_at"], "record": found}
    return for_role(shown, role)


# --- data quality ---


async def load_quality() -> dict:
    """The states of all sources, and their unknown records."""
    states = await read_states()
    unknown = await asyncio.gather(*(store.read_unknown(source) for source in states))
    return {"states": states, "unknown": dict(zip(states, unknown, strict=True))}


async def quality(role: str, now: datetime) -> dict:
    """What is wrong with each source."""
    data = await cached("quality", load_quality)
    plans = load_plans()
    apps = get_apps()
    statuses = {app.id: app_statuses(app, data["states"], plans, now) for app in apps.values()}
    sources = []
    for source, state in data["states"].items():
        unknown = data["unknown"][source]
        sources.append(
            {
                "name": source,
                "schedule": plans[source].schedule if source in plans else None,
                "plan": plan_status(source),
                "completed_at": state["completed_at"],
                "failure": state["failure"],
                "waiting": state["waiting"],
                "rejected": state["rejected"],
                "stale": [app_id for app_id in apps if statuses[app_id].get(source) == "stale"],
                "never": [app_id for app_id in apps if statuses[app_id].get(source) == "never"],
                "errors": make_list(source, state["errors"], role),
                "missing": make_list(source, state["missing"], role),
                "incomplete": make_list(source, state["incomplete"], role),
                "unknown": make_list(source, unknown["records"], role, unknown["count"]),
            }
        )
    names = {app.id: app.name for app in apps.values()}
    return for_role({"sources": sources, "names": names}, role)
