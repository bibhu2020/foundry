"""Adds the test source like a developer would: AI draft, approval, IDs in the catalog, collection.

python -m evals.drafting     costs about a cent: it asks the model once or twice

It works in a copy of the plans and the catalog, and with the database in memory. The test source runs on port 8207.
"""

import asyncio
import builtins
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import yaml
from appvitals import catalog, collect, draft_plan, plans, scoring, store, views
from appvitals.clients import close_all
from appvitals.config import DATA_DIR
from simulated import servers

from evals.collecting import moment_of, set_time, start_empty
from evals.results import Results

ADDRESS = f"http://127.0.0.1:{servers.TEST_PORT}/mcp"
COMMAND = ["--source", "test", "--server", ADDRESS, "--schedule", "hourly", "--tool", "list_items"]
COMMAND += ["--ids-argument", "services", "--arguments", '{"days": 30}']
DAY = 91


def add_to_catalog(folder: Path) -> list[str]:
    """Give five applications an ID in the test source. Returns these applications."""
    entries = yaml.safe_load((DATA_DIR / "catalog.yaml").read_text(encoding="utf-8"))
    for entry, service in zip(entries, servers.TEST_SERVICES, strict=False):
        entry["source_ids"]["test"] = [service]
    file = folder / "catalog.yaml"
    file.write_text(yaml.safe_dump(entries), encoding="utf-8")
    apps = catalog.load_catalog(file)
    catalog.get_apps.cache_clear()
    catalog.load_catalog = lambda _: apps
    return [entry["id"] for entry in entries[: len(servers.TEST_SERVICES)]]


def expected_records(service: str) -> list[dict]:
    """The records of a service in our format, written by hand from the fields of the test source."""
    found = []
    for item in servers.make_test_items(moment_of(DAY).date()):
        if item["service"] != service:
            continue
        due = None
        if item["due"]:
            due = f"{date.fromisoformat(item['due']) + timedelta(days=1)}T00:00:00+00:00"
        record = {"id": item["item_key"], "title": item["summary"], "status": item["status"], "due_at": due}
        found.append({**record, "minutes": int(item["downtime_hours"] * 60), "catalog_id": service})
    return sorted(found, key=lambda record: record["id"])


async def wait_for_server() -> None:
    """Until the test source answers."""
    for _ in range(50):
        try:
            await draft_plan.list_tools(ADDRESS)
            return
        except draft_plan.Stop:
            await asyncio.sleep(0.1)
    raise SystemExit("The test source doesn't start. Is port 8207 in use?")


async def add_source(results: Results, folder: Path) -> None:
    """All steps of a developer, and what must be true after each."""
    others = {path.name: plans.fingerprint(path) for path in plans.PLANS_DIR.glob("*.yaml")}
    saved = await draft_plan.run(draft_plan.read_options(COMMAND))
    results.add("A right plan is drafted", 1, [] if saved else ["not saved"])
    if not saved:
        return
    print(plans.plan_file("test").read_text(encoding="utf-8"))

    app_ids = add_to_catalog(folder)
    now = moment_of(DAY)
    await collect.collect_source(plans.load_plans()["test"], now, waits=())
    failure = (await store.read_source_state("test"))["failure"]
    refused = failure is not None and failure["reason"] == collect.NOT_APPROVED
    results.add("The draft isn't used before its approval", 1, [] if refused else [failure])

    builtins.input = lambda question: "y"
    plans.approve("test")
    await collect.collect_source(plans.load_plans()["test"], now, waits=())
    wrong = []
    for app_id, service in zip(app_ids, servers.TEST_SERVICES, strict=True):
        snapshot = await store.latest_snapshot(app_id, "test", now)
        records = {record["id"]: record for record in snapshot["records"]} if snapshot else {}
        for record in expected_records(service):
            if records.pop(record["id"], None) != record:
                wrong.append({"app": app_id, "record": record["id"]})
        wrong += [{"app": app_id, "too much": record_id} for record_id in records]
    results.add("Records of the test source", 30, wrong)

    await scoring.update_results(app_ids, now)
    views.clear_cache()
    missing = []
    for app_id in app_ids:
        shown = await views.application(catalog.get_apps()[app_id], "everyone", now)
        source = next(source for source in shown["sources"] if source["name"] == "test")
        if source["open"]["count"] != 6 or source["status"] != "fresh":
            missing.append(app_id)
    results.add("Applications that show it", len(app_ids), missing)

    after = {path.name: plans.fingerprint(path) for path in plans.PLANS_DIR.glob("*.yaml") if path.stem != "test"}
    results.add("Other plans are unchanged and approved", len(others), changed_plans(others, after))


def changed_plans(before: dict, after: dict) -> list[str]:
    """Plans with another content, or that aren't approved any more."""
    changed = [name for name in before if after.get(name) != before[name]]
    return changed + [name for name in after if not plans.is_approved(name.removesuffix(".yaml"))]


async def run() -> bool:
    """All measures of this part."""
    results = Results("drafting")
    original = plans.PLANS_DIR
    await start_empty()
    set_time(moment_of(DAY))
    await store.take_lock()
    server = asyncio.create_task(servers.run_server(servers.test_server, servers.TEST_PORT))
    try:
        await wait_for_server()
        with tempfile.TemporaryDirectory() as folder:
            plans.PLANS_DIR = Path(folder) / "plans"
            shutil.copytree(original, plans.PLANS_DIR)
            await add_source(results, Path(folder))
    finally:
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)
        await close_all()
    return results.save()


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(run()) else 1)
