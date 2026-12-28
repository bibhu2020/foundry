"""The six simulated MCP servers. They answer with the made-up data, as it would look at this moment.

python -m simulated.servers
python -m simulated.servers --problem s360=empty     also: error, slow. Can be given several times
python -m simulated.servers --with-test-source       also a small seventh source, to try adding one
"""

import argparse
import asyncio
import json
from datetime import UTC, date, datetime, time, timedelta
from datetime import timezone as fixed_zone
from functools import cache

from appvitals import store
from appvitals.clients import close_all
from appvitals.config import DATA_DIR
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel

PORTS = {"icm": 8201, "slo": 8202, "ado": 8203, "s360": 8204, "governance": 8205, "web": 8206}
TEST_PORT = 8207
PROBLEM_KINDS = ("empty", "error", "slow")
PAGE_SIZE = 500
SLOW_SECONDS = 60
DAYS_BEFORE_TODAY = 90  # without loaded data, today is day 91
DAY = 24 * 60  # minutes
INDIA = fixed_zone(timedelta(hours=5, minutes=30))  # IcM answers in another time zone than the others
ONLY_READS = ToolAnnotations(read_only_hint=True)

problems = {}  # source -> kind, from the command line
clock = store.now  # loading and tests replace it
known_start = None  # (when it was read, first day)


# --- the story and its time ---


@cache
def read_story() -> dict:
    """The made-up data. See make_story.py."""
    return json.loads((DATA_DIR / "story" / "story.json").read_text(encoding="utf-8"))


async def story_start() -> datetime:
    """The start of day 1. Read from the database at most once a minute."""
    global known_start
    now = store.now()
    if known_start is None or now - known_start[0] > timedelta(minutes=1):
        known_start = (now, await read_first_day() or now.date() - timedelta(days=DAYS_BEFORE_TODAY))
    return datetime.combine(known_start[1], time(), UTC)


async def read_first_day() -> date | None:
    """The saved date of day 1. None if nothing was loaded, or if the database can't be reached."""
    try:
        first_day = await store.read_first_day()
    except Exception as error:  # noqa: BLE001 - the servers also work without the database
        print(f"No start date from the database ({type(error).__name__}). Today is day 91.")
        return None
    return date.fromisoformat(first_day) if first_day else None


def minutes_since(start: datetime, moment: datetime) -> int:
    """The time in the story."""
    return int((moment - start).total_seconds() // 60)


def day_of(minute: int) -> int:
    """The day of the story. The first one is 1."""
    return minute // DAY + 1


def show_time(start: datetime, minute: int | None, zone=UTC) -> str | None:
    """A time as ISO text. UTC is shown as "Z"."""
    if minute is None:
        return None
    moment = start + timedelta(minutes=minute)
    return moment.astimezone(zone).isoformat().replace("+00:00", "Z")


def show_day(start: datetime, day: int | None) -> str | None:
    """A day as a date."""
    if day is None:
        return None
    return (start + timedelta(days=day - 1)).date().isoformat()


def is_wanted(value: str, ids: list[str] | None) -> bool:
    """Whether a record belongs to one of these IDs. Without IDs, all are wanted."""
    return ids is None or value in ids


# --- what is visible at a moment, one function for each source ---


def visible_incidents(story: dict, start: datetime, minute: int, teams, days: int, include_open: bool) -> list[dict]:
    """Incidents created in the last days, and open ones whatever their age."""
    found = []
    for incident in story["incidents"]:
        if incident["created"] > minute or not is_wanted(incident["owning_team"], teams):
            continue
        mitigated = incident["mitigated"]
        if mitigated is not None and mitigated > minute:
            mitigated = None  # that is still to come
        is_recent = incident["created"] >= minute - days * DAY
        is_open = mitigated is None
        if is_recent or (include_open and is_open):
            found.append(
                {
                    "incident_id": incident["incident_id"],
                    "owning_team": incident["owning_team"],
                    "sev": f"Sev{incident['sev']}",
                    "state": "Active" if is_open else "Mitigated",
                    "title": incident["title"],
                    "root_cause": None if is_open else incident["root_cause"],
                    "created": show_time(start, incident["created"], INDIA),
                    "mitigated": show_time(start, mitigated, INDIA),
                    "contact_name": incident["contact_name"],
                }
            )
    return found


def visible_slo_results(story: dict, start: datetime, minute: int, slo_ids, days: int) -> list[dict]:
    """One result for each SLO and day. The numbers of today grow during the day."""
    today = day_of(minute)
    found = []
    for slo in story["slos"]:
        if not is_wanted(slo["slo_id"], slo_ids) or today in slo["missing_days"]:
            continue
        for day in range(max(1, today - days + 1), min(today, len(slo["days"])) + 1):
            found.append(show_slo_day(start, slo, day, minute))
    for slo_id, day in story["repeated_slo_days"]:
        for result in list(found):
            if result["result_id"] == f"{slo_id}_{show_day(start, day)}":
                found.append(result)
    return found


def show_slo_day(start: datetime, slo: dict, day: int, minute: int) -> dict:
    """The result of one SLO on one day."""
    total, good = slo["days"][day - 1]
    if day == day_of(minute):
        passed = minute % DAY
        failed = (total - good) * passed // DAY
        total = total * passed // DAY
        good = total - failed
    return {
        "result_id": f"{slo['slo_id']}_{show_day(start, day)}",
        "slo_id": slo["slo_id"],
        "name": slo["name"],
        "target": slo["target"],
        "day": show_day(start, day),
        "good_requests": good,
        "total_requests": total,
    }


def visible_requests(story: dict, start: datetime, minute: int, area_paths, days: int) -> list[dict]:
    """Open requests, and those closed in the last days. An area includes those below it."""
    found = []
    for request in story["requests"]:
        if request["opened"] > minute or not is_in_area(request["area_path"], area_paths):
            continue
        closed = request["closed"]
        if closed is not None and closed > minute:
            closed = None  # that is still to come
        if closed is None or closed >= minute - days * DAY:
            found.append(
                {
                    "id": request["id"],
                    "area_path": request["area_path"],
                    "title": request["title"],
                    "state": "Active" if closed is None else "Closed",
                    "opened": show_time(start, request["opened"]),
                    "closed": show_time(start, closed),
                    "sla_due": show_time(start, request["sla_due"]),
                    "assigned_to": request["assigned_to"],
                }
            )
    return found


def is_in_area(area_path: str, wanted: list[str] | None) -> bool:
    """Whether a path is one of these, or below one of them."""
    if wanted is None:
        return True
    return any(area_path == path or area_path.startswith(path + "\\") for path in wanted)


def is_open_at(minute: int, opened: int, ended: int | None) -> bool:
    """Whether something has started and hasn't ended yet."""
    return opened <= minute and (ended is None or ended > minute)


def visible_actions(story: dict, start: datetime, minute: int, service_ids) -> list[dict]:
    """S360 items that aren't done."""
    found = []
    for action in story["actions"]:
        if is_wanted(action["service_id"], service_ids) and is_open_at(minute, action["opened"], action["closed"]):
            found.append(
                {
                    "item_id": action["item_id"],
                    "service_id": action["service_id"],
                    "title": action["title"],
                    "severity": action["severity"],
                    "due_date": show_day(start, action["due_day"]),
                }
            )
    return found


def visible_alerts(story: dict, start: datetime, minute: int, repositories) -> list[dict]:
    """Vulnerabilities that aren't fixed."""
    found = []
    for alert in story["alerts"]:
        if is_wanted(alert["repository"], repositories) and is_open_at(minute, alert["opened"], alert["fixed"]):
            found.append(
                {
                    "alert_id": alert["alert_id"],
                    "repository": alert["repository"],
                    "tool": alert["tool"],
                    "cve": alert["cve"],
                    "title": alert["title"],
                    "severity": alert["severity"],
                    "fix_deadline": show_day(start, alert["deadline_day"]),
                }
            )
    return found


def visible_scans(story: dict, start: datetime, minute: int, properties) -> list[dict]:
    """The scan of today for each website, with the issues that aren't fixed."""
    today = day_of(minute)
    found = []
    for scan in story["scans"]:
        if not is_wanted(scan["property"], properties) or today in scan["missing_days"]:
            continue
        issues = []
        for issue in scan["issues"]:
            is_fixed = issue["fixed_day"] is not None and issue["fixed_day"] <= today
            if issue["first_seen_day"] <= today and not is_fixed:
                issues.append(
                    {
                        "issue_id": issue["issue_id"],
                        "type": issue["type"],
                        "severity": issue["severity"],
                        "title": issue["title"],
                        "first_seen": show_day(start, issue["first_seen_day"]),
                    }
                )
        found.append({"property": scan["property"], "scan_date": show_day(start, today), "issues": issues})
    return found


# --- answers ---


async def current_time(source: str) -> tuple[datetime, int, bool]:
    """Start of the story, minute of the story, and whether the source must answer with nothing."""
    start = await story_start()
    minute = minutes_since(start, clock())
    kind = problems.get(source)
    for problem in read_story()["problems"]:
        if problem["source"] == source and problem["day"] == day_of(minute):
            kind = problem["kind"]
    if kind == "error":
        raise ToolError("The source is down")
    if kind == "slow":
        await asyncio.sleep(SLOW_SECONDS)
    return start, minute, kind == "empty"


def cut_page(records: list[dict], cursor: str | None) -> tuple[list[dict], str | None]:
    """One page, and the cursor of the next one. The cursor is a position."""
    first = int(cursor or 0)
    after = first + PAGE_SIZE
    next_cursor = str(after) if after < len(records) else None
    return records[first:after], next_cursor


# --- the servers. The shape of each answer must be declared, or the client gets no structured data ---


class Incident(BaseModel):
    incident_id: int
    owning_team: str
    sev: str
    state: str
    title: str
    root_cause: str | None
    created: str
    mitigated: str | None
    contact_name: str


class Incidents(BaseModel):
    incidents: list[Incident]
    next_cursor: str | None


class SloResult(BaseModel):
    result_id: str
    slo_id: str
    name: str
    target: str
    day: str
    good_requests: int
    total_requests: int


class SloResults(BaseModel):
    results: list[SloResult]
    next_cursor: str | None


class WorkRequest(BaseModel):
    id: int
    area_path: str
    title: str
    state: str
    opened: str
    closed: str | None
    sla_due: str | None
    assigned_to: str


class WorkRequests(BaseModel):
    requests: list[WorkRequest]
    next_cursor: str | None


class ActionItem(BaseModel):
    item_id: str
    service_id: str
    title: str
    severity: str
    due_date: str | None


class ActionItems(BaseModel):
    items: list[ActionItem]
    next_cursor: str | None


class Alert(BaseModel):
    alert_id: str
    repository: str
    tool: str
    cve: str | None
    title: str
    severity: str
    fix_deadline: str | None


class Alerts(BaseModel):
    alerts: list[Alert]
    next_cursor: str | None


class WebIssue(BaseModel):
    issue_id: str
    type: str
    severity: str
    title: str
    first_seen: str


class Scan(BaseModel):
    property: str
    scan_date: str
    issues: list[WebIssue]


class Scans(BaseModel):
    scans: list[Scan]
    next_cursor: str | None


# The log level hides one line per request. Errors are still shown
SERVERS = {source: MCPServer(source, log_level="WARNING") for source in PORTS}


@SERVERS["icm"].tool(annotations=ONLY_READS)
async def search_incidents(
    teams: list[str] | None = None,
    created_within_days: int = 30,
    include_open: bool = True,
    cursor: str | None = None,
) -> Incidents:
    """Incidents of all teams, or of these teams."""
    start, minute, is_empty = await current_time("icm")
    found = visible_incidents(read_story(), start, minute, teams, created_within_days, include_open)
    page, next_cursor = cut_page([] if is_empty else found, cursor)
    return Incidents(incidents=page, next_cursor=next_cursor)


@SERVERS["slo"].tool(annotations=ONLY_READS)
async def get_slo_results(slo_ids: list[str] | None = None, days: int = 30, cursor: str | None = None) -> SloResults:
    """The result of each SLO for each of the last days."""
    start, minute, is_empty = await current_time("slo")
    found = visible_slo_results(read_story(), start, minute, slo_ids, days)
    page, next_cursor = cut_page([] if is_empty else found, cursor)
    return SloResults(results=page, next_cursor=next_cursor)


@SERVERS["ado"].tool(annotations=ONLY_READS)
async def list_requests(
    area_paths: list[str] | None = None, closed_within_days: int = 30, cursor: str | None = None
) -> WorkRequests:
    """Open requests, and those closed in the last days."""
    start, minute, is_empty = await current_time("ado")
    found = visible_requests(read_story(), start, minute, area_paths, closed_within_days)
    page, next_cursor = cut_page([] if is_empty else found, cursor)
    return WorkRequests(requests=page, next_cursor=next_cursor)


@SERVERS["s360"].tool(annotations=ONLY_READS)
async def list_action_items(service_ids: list[str] | None = None, cursor: str | None = None) -> ActionItems:
    """Action items that aren't done."""
    start, minute, is_empty = await current_time("s360")
    found = visible_actions(read_story(), start, minute, service_ids)
    page, next_cursor = cut_page([] if is_empty else found, cursor)
    return ActionItems(items=page, next_cursor=next_cursor)


@SERVERS["governance"].tool(annotations=ONLY_READS)
async def list_alerts(repositories: list[str] | None = None, cursor: str | None = None) -> Alerts:
    """Vulnerabilities that aren't fixed."""
    start, minute, is_empty = await current_time("governance")
    found = visible_alerts(read_story(), start, minute, repositories)
    page, next_cursor = cut_page([] if is_empty else found, cursor)
    return Alerts(alerts=page, next_cursor=next_cursor)


@SERVERS["web"].tool(annotations=ONLY_READS)
async def get_latest_scans(properties: list[str] | None = None, cursor: str | None = None) -> Scans:
    """The latest scan of each website."""
    start, minute, is_empty = await current_time("web")
    found = visible_scans(read_story(), start, minute, properties)
    page, next_cursor = cut_page([] if is_empty else found, cursor)
    return Scans(scans=page, next_cursor=next_cursor)


# --- the test source: a seventh source, to try adding one ---

TEST_SERVICES = ("test-checkout", "test-search", "test-portal", "test-routes", "test-chat")
TEST_PAGE_SIZE = 20  # so that its 30 records need two pages


class TestItem(BaseModel):
    item_key: str
    service: str
    summary: str
    status: str
    due: str | None
    downtime_hours: float
    reporter_email: str


class TestItems(BaseModel):
    items: list[TestItem]
    next_cursor: str | None


def make_test_items(today: date) -> list[dict]:
    """6 records for each of the 5 services. Every fifth has no due date."""
    items = []
    for number in range(30):
        due = None if number % 5 == 4 else (today + timedelta(days=number - 10)).isoformat()
        items.append(
            {
                "item_key": f"TEST-{number + 1}",
                "service": TEST_SERVICES[number % len(TEST_SERVICES)],
                "summary": f"Check number {number + 1} of the test source",
                "status": ("Open", "In progress", "Blocked")[number % 3],
                "due": due,
                "downtime_hours": number % 4 * 0.75,
                "reporter_email": "reporter@contoso.example",
            }
        )
    return items


test_server = MCPServer("test", log_level="WARNING")


@test_server.tool(annotations=ONLY_READS)
async def list_items(services: list[str] | None = None, days: int = 30, cursor: str | None = None) -> TestItems:
    """Checks that are due in the next days, or that have no date."""
    last = (clock().date() + timedelta(days=days)).isoformat()
    found = []
    for item in make_test_items(clock().date()):
        if is_wanted(item["service"], services) and (item["due"] is None or item["due"] <= last):
            found.append(item)
    start = int(cursor or 0)
    end = start + TEST_PAGE_SIZE
    return TestItems(items=found[start:end], next_cursor=str(end) if end < len(found) else None)


# --- command line ---


async def run_server(server: MCPServer, port: int) -> None:
    """Run one server until it is stopped."""
    await server.run_streamable_http_async(host="127.0.0.1", port=port, stateless_http=True, json_response=True)


async def run_all(with_test_source: bool) -> None:
    """Run all servers in this program until it is stopped."""
    running = []
    for source, server in SERVERS.items():
        print(f"{source}: http://127.0.0.1:{PORTS[source]}/mcp")
        running.append(run_server(server, PORTS[source]))
    if with_test_source:
        print(f"test: http://127.0.0.1:{TEST_PORT}/mcp")
        running.append(run_server(test_server, TEST_PORT))
    try:
        await asyncio.gather(*running)
    finally:
        await close_all()


def read_problem(text: str) -> tuple[str, str]:
    """ "s360=empty" -> ("s360", "empty")."""
    source, _, kind = text.partition("=")
    if source not in PORTS or kind not in PROBLEM_KINDS:
        raise argparse.ArgumentTypeError(f"use a source and a problem, such as s360=empty. Problems: {PROBLEM_KINDS}")
    return source, kind


def main() -> None:
    """Read the command line, and run the servers."""
    parser = argparse.ArgumentParser(description="The six simulated MCP servers")
    parser.add_argument("--problem", action="append", type=read_problem, default=[], help="such as s360=empty")
    parser.add_argument("--with-test-source", action="store_true", help="also a small seventh source")
    arguments = parser.parse_args()
    problems.update(arguments.problem)
    try:
        asyncio.run(run_all(arguments.with_test_source))
    except KeyboardInterrupt:
        print("Stopped")


if __name__ == "__main__":
    main()
