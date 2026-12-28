"""Checks collecting against the story. Free: it uses the database in memory, and the servers without HTTP.

python -m evals.collecting

The expected values are calculated here, directly from story.json, and not with the code that is checked.
"""

import asyncio
import hashlib
import json
import shutil
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from appvitals import collect, plans, store
from appvitals.catalog import CatalogError, load_catalog
from appvitals.clients import close_all
from appvitals.config import DATA_DIR, SOURCES
from simulated import servers
from simulated.memory import use_memory

from evals.results import Results

FIRST_DAY = datetime(2026, 9, 28, tzinfo=UTC)
DAY = 24 * 60  # minutes
COMPARED_DAYS = (30, 56, 84, 91)  # 56: an unknown severity, 84: a missing SLO and website
STORY_FILE = DATA_DIR / "story" / "story.json"
STORY = json.loads(STORY_FILE.read_text(encoding="utf-8"))
CATALOG = yaml.safe_load((DATA_DIR / "catalog.yaml").read_text(encoding="utf-8"))
PLANTED = json.loads((DATA_DIR / "_eval" / "planted.json").read_text(encoding="utf-8"))


# --- the scripted time ---


def moment_of(day: int, hour: float = 23.5) -> datetime:
    """A time in the story."""
    return FIRST_DAY + timedelta(days=day - 1, hours=hour)


def set_time(moment: datetime) -> None:
    """Move the clock of the servers and of the database."""
    servers.clock = lambda: moment
    store.now = lambda: moment


async def start_empty() -> dict:
    """An empty database, and servers without problems."""
    containers = use_memory()
    servers.known_start = None
    servers.problems.clear()
    first_day = {"id": "start", "scope": "samples", "first_day": FIRST_DAY.date().isoformat()}
    await containers["state"].create_item(first_day)
    return containers


async def collect_at(source: str, moment: datetime) -> list[str]:
    """One collection at this time."""
    set_time(moment)
    await store.take_lock()
    plan = plans.load_plans()[source].model_copy(update={"server": servers.SERVERS[source]})
    return await collect.collect_source(plan, moment, waits=())


# --- expected records, from the story ---


def as_time(minute: int | None) -> str | None:
    return None if minute is None else (FIRST_DAY + timedelta(minutes=minute)).isoformat()


def as_day(day: int) -> str:
    return (FIRST_DAY + timedelta(days=day - 1)).date().isoformat()


def as_deadline(day: int | None) -> str | None:
    return None if day is None else (FIRST_DAY + timedelta(days=day)).isoformat()


def without_emails(title: str) -> str:
    for address in PLANTED["emails"]:
        title = title.replace(address, "[email]")
    return title


def expected_incidents(ids: list[str], minute: int) -> dict:
    found = {}
    for incident in STORY["incidents"]:
        created, mitigated = incident["created"], incident["mitigated"]
        if mitigated is not None and mitigated > minute:
            mitigated = None
        is_recent = minute - 30 * DAY <= created <= minute
        is_open = created <= minute and mitigated is None
        if incident["owning_team"] in ids and (is_recent or is_open):
            found[str(incident["incident_id"])] = {
                "severity": incident["sev"],
                "title": incident["title"],
                "cause": None if mitigated is None else incident["root_cause"],
                "created_at": as_time(created),
                "mitigated_at": as_time(mitigated),
            }
    return found


def expected_slo_days(ids: list[str], minute: int) -> dict | None:
    today = minute // DAY + 1
    found = {}
    for slo in STORY["slos"]:
        if slo["slo_id"] not in ids:
            continue
        if today in slo["missing_days"]:
            return None  # the whole application counts as not read
        for day in range(max(1, today - 29), today + 1):
            total, good = slo["days"][day - 1]
            if day == today:
                failed = (total - good) * (minute % DAY) // DAY
                total = total * (minute % DAY) // DAY
                good = total - failed
            found[f"{slo['slo_id']}_{as_day(day)}"] = {
                "slo_id": slo["slo_id"],
                "name": slo["name"],
                "target": {"99.9%": "0.999", "99.5%": "0.995", "99%": "0.99"}[slo["target"]],
                "day": as_day(day),
                "good": good,
                "total": total,
            }
    return found


def expected_requests(ids: list[str], minute: int) -> dict:
    found = {}
    for request in STORY["requests"]:
        closed = request["closed"]
        if closed is not None and closed > minute:
            closed = None
        is_ours = any(request["area_path"] == path or request["area_path"].startswith(path + "\\") for path in ids)
        if is_ours and request["opened"] <= minute and (closed is None or closed >= minute - 30 * DAY):
            found[str(request["id"])] = {
                "title": without_emails(request["title"]),
                "opened_at": as_time(request["opened"]),
                "closed_at": as_time(closed),
                "sla_at": as_time(request["sla_due"]),
            }
    return found


def expected_actions(ids: list[str], minute: int) -> dict | None:
    found = {}
    for action in STORY["actions"]:
        is_done = action["closed"] is not None and action["closed"] <= minute
        if action["service_id"] not in ids or action["opened"] > minute or is_done:
            continue
        if action["severity"] == "Urgent":
            return None  # can't be converted, so the application keeps its old data
        found[action["item_id"]] = {
            "title": action["title"],
            "severity": action["severity"].lower(),
            "due_at": as_deadline(action["due_day"]),
        }
    return found


def expected_alerts(ids: list[str], minute: int) -> dict:
    by_key = {}  # the same vulnerability in the same repository counts once
    for alert in STORY["alerts"]:
        is_fixed = alert["fixed"] is not None and alert["fixed"] <= minute
        if alert["repository"] in ids and alert["opened"] <= minute and not is_fixed:
            by_key[alert["repository"], alert["cve"] or alert["alert_id"]] = alert
    found = {}
    for alert in by_key.values():
        found[alert["alert_id"]] = {
            "repository": alert["repository"],
            "tool": alert["tool"],
            "cve": alert["cve"],
            "title": alert["title"],
            "severity": alert["severity"],
            "fix_by": as_deadline(alert["deadline_day"]),
        }
    return found


def expected_scans(ids: list[str], minute: int) -> dict | None:
    today = minute // DAY + 1
    found = {}
    for scan in STORY["scans"]:
        if scan["property"] not in ids:
            continue
        if today in scan["missing_days"]:
            return None
        issues = []
        for issue in scan["issues"]:
            if issue["first_seen_day"] <= today and (issue["fixed_day"] is None or issue["fixed_day"] > today):
                issues.append(
                    {
                        "id": issue["issue_id"],
                        "type": issue["type"],
                        "severity": issue["severity"].lower(),
                        "title": issue["title"],
                        "first_seen": as_day(issue["first_seen_day"]),
                    }
                )
        issues.sort(key=lambda issue: issue["id"])
        found[scan["property"]] = {"scanned_on": as_day(today), "items": issues}
    return found


EXPECTED = {
    "icm": expected_incidents,
    "slo": expected_slo_days,
    "ado": expected_requests,
    "s360": expected_actions,
    "governance": expected_alerts,
    "web": expected_scans,
}


# --- measures ---


async def check_records(results: Results) -> dict:
    """Collect some days, and compare every record of every application. Returns the containers."""
    total = 0
    mistakes = []
    unknown_total = 0
    unknown_mistakes = []
    containers = await start_empty()
    for day in COMPARED_DAYS:
        moment = moment_of(day)
        minute = int((moment - FIRST_DAY).total_seconds() // 60)
        for source in SOURCES:
            await collect_at(source, moment)
            for entry in CATALOG:
                ids = entry["source_ids"][source]
                if ids == "none":
                    continue
                expected = EXPECTED[source](ids, minute)
                found = await records_of(entry["id"], source, moment)
                places = {*(expected or {}), *(found or {})} or {"none"}
                total += len(places)
                for record_id in places:
                    same_kind = (expected is None) == (found is None)
                    if not same_kind or (expected or {}).get(record_id) != (found or {}).get(record_id):
                        mistakes.append({"day": day, "source": source, "app": entry["id"], "record": record_id})
        if day == 91:
            for source in SOURCES:
                listed = str(containers["state"].items["unknown", source]["records"])
                for record_id in PLANTED["unknown"][source]:
                    unknown_total += 1
                    if record_id not in listed:
                        unknown_mistakes.append({"source": source, "record": record_id})
    results.add("Assigning, converting, counting", total, mistakes)
    results.add("Unknown records are listed", unknown_total, unknown_mistakes)
    return containers


async def records_of(app_id: str, source: str, moment: datetime) -> dict | None:
    """The records of the snapshot that was collected right now, by ID."""
    snapshot = await store.latest_snapshot(app_id, source, moment)
    if snapshot is None or snapshot["collected_at"] != moment.isoformat():
        return None
    found = {}
    for record in snapshot["records"]:
        found[record["id"]] = {key: value for key, value in record.items() if key not in ("id", "catalog_id")}
    if len(found) != len(snapshot["records"]):
        found["duplicate"] = {}
    return found


def check_stored_items(results: Results, containers: dict) -> None:
    """Each item expires when it should, and holds no names or email addresses."""
    now = store.now()
    keep_days = {"snapshot": 90, "unknown": 90, "run": 30}
    items = []
    for item in containers["snapshots"].items.values():
        items.append(("snapshot", item["collected_at"], item))
    for item in containers["state"].items.values():
        if item["scope"] in ("unknown", "run"):
            items.append((item["scope"], item.get("collected_at") or item["started_at"], item))

    wrong_expiry = []
    persons = []
    for kind, start, item in items:
        # Items of earlier days were saved when the clock showed that day, so their full time was left
        if item["ttl"] != keep_days[kind] * 24 * 3600 or datetime.fromisoformat(start) > now:
            wrong_expiry.append(item["id"])
        text = json.dumps(item, ensure_ascii=False)
        if any(word in text for word in [*PLANTED["persons"], *PLANTED["emails"], "@"]):
            persons.append(item["id"])
    results.add("Expiry of stored items", len(items), wrong_expiry)
    results.add("No names or email addresses", len(items), persons)


async def check_scripted_days(results: Results) -> None:
    """What happens to one incident of Contoso Checkout, and when a snapshot is saved."""
    containers = await start_empty()
    app_id = "contoso-checkout"
    story_before = hashlib.sha256(STORY_FILE.read_bytes()).hexdigest()
    cases = {}

    async def look(day: int, hour: float) -> tuple[bool, dict, int]:
        """Collect. Returns whether the application has new data, its Sev 1 incidents, and its snapshots."""
        changed = await collect_at("icm", moment_of(day, hour))
        records = await records_of_latest(app_id)
        severe = {key: record for key, record in records.items() if record["severity"] == 1}
        saved = [key for key in containers["snapshots"].items if key[0] == app_id]
        return app_id in changed, severe, len(saved)

    _, severe, saved = await look(80, 12)
    cases["before"] = severe == {} and saved == 1
    is_new, severe, saved = await look(81, 1)
    cases["new"] = is_new and [record["mitigated_at"] for record in severe.values()] == [None] and saved == 2
    is_new, severe, saved = await look(81, 2)
    mitigated = [record["mitigated_at"] for record in severe.values()]
    cases["changed"] = is_new and mitigated == [as_time(80 * DAY + 95)] and saved == 3
    is_new, _, saved = await look(81, 3)
    cases["unchanged on the same day"] = not is_new and saved == 3
    is_new, _, saved = await look(82, 1)
    cases["unchanged on the next day"] = not is_new and saved == 4
    is_new, severe, saved = await look(86, 1)
    cases["after 3 days off"] = not is_new and len(severe) == 1 and saved == 5
    is_new, severe, saved = await look(112, 1)
    cases["left the 30 days"] = is_new and severe == {} and saved == 6
    cases["story.json unchanged"] = hashlib.sha256(STORY_FILE.read_bytes()).hexdigest() == story_before
    results.add("Collecting on scripted days", len(cases), wrong_cases(cases))


async def records_of_latest(app_id: str) -> dict:
    """The records of the latest used snapshot of IcM, by ID."""
    snapshot = await store.latest_snapshot(app_id, "icm", store.now())
    return {record["id"]: record for record in snapshot["records"]}


def wrong_cases(cases: dict[str, bool]) -> list[str]:
    return [name for name, ok in cases.items() if not ok]


async def check_problems(results: Results) -> None:
    """One case for each row about collecting in the tables of the design, sections 5 and 12."""
    cases = {}

    # Section 5: incomplete and missing records
    await start_empty()
    for source in ("s360", "slo", "web"):
        await collect_at(source, moment_of(54))
    await collect_at("s360", moment_of(55))
    state = await store.read_source_state("s360")
    urgent = PLANTED["unknown_severity"]
    error = {"app_id": urgent["app_id"], "record": urgent["id"], "field": "severity"}
    kept = await store.latest_snapshot(urgent["app_id"], "s360", store.now())
    others = [app["read_at"] for app_id, app in state["apps"].items() if app_id != urgent["app_id"]]
    cases["one record can't be converted"] = (
        state["errors"] == [error]
        and kept["collected_at"] == moment_of(54).isoformat()
        and set(others) == {moment_of(55).isoformat()}
    )
    for source in ("s360", "governance", "ado"):
        await collect_at(source, moment_of(84))
    listed = set()
    for source in ("s360", "governance", "ado"):
        for entry in (await store.read_source_state(source))["incomplete"]:
            listed.add((source, entry["record"]))
    cases["date is missing"] = all((entry["source"], entry["id"]) in listed for entry in PLANTED["without_date"])
    for source, app_id in (("slo", "order-tracking"), ("web", "ticket-desk")):
        await collect_at(source, moment_of(84))
        state = await store.read_source_state(source)
        missing = [entry["app_id"] for entry in state["missing"]]
        is_not_read = state["apps"][app_id]["read_at"] == moment_of(54).isoformat()
        cases[f"second result is missing: {source}"] = missing == [app_id] and is_not_read
    snapshot = await store.latest_snapshot("archive-store", "ado", store.now())
    cases["no records are a good result"] = snapshot["records"] == []

    # Section 5: suspicious data
    await start_empty()
    await collect_at("s360", moment_of(40))
    state = await store.read_source_state("s360")
    cases["first collection is always used"] = state["waiting"] is None and len(state["apps"]) == 42
    for answer in ("accept", "reject", "normal", "suspicious again"):
        cases[f"suspicious, then {answer}"] = await suspicious_then(answer)

    # Section 12
    await start_empty()
    await collect_at("governance", moment_of(69))
    await collect_at("governance", moment_of(70))
    state = await store.read_source_state("governance")
    next_try = (moment_of(70) + timedelta(minutes=15)).isoformat()
    cases["source is down"] = state["next_try_at"] == next_try and state["completed_at"] == moment_of(69).isoformat()
    await collect_at("governance", moment_of(73))
    state = await store.read_source_state("governance")
    cases["source is back"] = state["failure"] is None and state["completed_at"] == moment_of(73).isoformat()
    await store.release_lock()
    other = {"id": "lock", "scope": "lock", "owner": "other", "expires_at": moment_of(74).isoformat()}
    await store.state.upsert_item(other)
    try:
        await collect_at("governance", moment_of(73, hour=23.6))
        cases["two backends"] = False
    except store.NoLock:
        cases["two backends"] = True
    cases["catalog is wrong"] = double_id_is_refused()
    results.add("Missing, failed and suspicious", len(cases), wrong_cases(cases))


async def suspicious_then(what: str) -> bool:
    """On day 40, S360 answers with nothing. Whether the right thing happens afterwards."""
    await start_empty()
    await collect_at("s360", moment_of(39))
    await collect_at("s360", moment_of(40))
    first = (await store.read_source_state("s360"))["waiting"]
    old = await store.latest_snapshot(CATALOG[0]["id"], "s360", store.now())
    if first is None or old["collected_at"] != moment_of(39).isoformat():
        return False

    if what == "suspicious again":
        await collect_at("s360", moment_of(40, hour=23.6))
        second = (await store.read_source_state("s360"))["waiting"]
        return second["collection"] != first["collection"] and await store.waiting_snapshots(first["collection"]) == []
    if what == "normal":
        changed = await collect_at("s360", moment_of(41))
        state = await store.read_source_state("s360")
        return bool(changed) and state["waiting"] is None and not state["rejected"]
    accepted = await collect.decide("s360", first["collection"], what == "accept", store.now())
    state = await store.read_source_state("s360")
    if what == "accept":
        return len(accepted) == 42 and all(app["count"] == 0 for app in state["apps"].values())
    return accepted == [] and state["rejected"] and any(app["count"] > 0 for app in state["apps"].values())


def double_id_is_refused() -> bool:
    """A copy of our catalog in which two applications have the same ID."""
    entries = json.loads(json.dumps(CATALOG))
    entries[1]["source_ids"]["icm"] = [entries[0]["source_ids"]["icm"][0].upper()]
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "catalog.yaml"
        file.write_text(yaml.safe_dump(entries), encoding="utf-8")
        try:
            load_catalog(file)
        except CatalogError as error:
            return entries[0]["id"] in str(error) and entries[1]["id"] in str(error)
    return False


async def check_plans(results: Results) -> None:
    """A plan that isn't approved exactly as it is must not be used. Tried in a copy."""
    cases = {}
    original = plans.PLANS_DIR
    with tempfile.TemporaryDirectory() as folder:
        plans.PLANS_DIR = Path(folder) / "plans"
        try:
            shutil.copytree(original, plans.PLANS_DIR)
            file = plans.plan_file("icm")
            file.write_text(file.read_text(encoding="utf-8").replace("_days: 30", "_days: 31"), encoding="utf-8")
            cases["one character changed"] = await is_refused("icm")
            (plans.PLANS_DIR / "approvals.json").write_text("{}", encoding="utf-8")
            cases["not approved"] = await is_refused("slo")
        finally:
            plans.PLANS_DIR = original
    results.add("Plans that must be refused", len(cases), wrong_cases(cases))


async def is_refused(source: str) -> bool:
    """Whether nothing is collected with this plan."""
    containers = await start_empty()
    changed = await collect_at(source, moment_of(91))
    state = await store.read_source_state(source)
    return changed == [] and state["failure"]["reason"] == "Plan not approved" and not containers["snapshots"].items


async def run() -> bool:
    """All measures of this part."""
    results = Results("collecting")
    containers = await check_records(results)
    check_stored_items(results, containers)
    await check_scripted_days(results)
    await check_problems(results)
    await check_plans(results)
    await close_all()
    return results.save()


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(run()) else 1)
