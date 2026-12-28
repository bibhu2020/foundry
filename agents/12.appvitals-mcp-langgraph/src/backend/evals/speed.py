"""Measures how fast pages, refreshes and collections are, with the real database.

Start the simulated servers and the backend first. Then: python -m evals.speed

It only reads pages and refreshes applications. The times of the collections come from their saved runs.
"""

import asyncio
import json
import sys
import time

import httpx
from appvitals import store
from appvitals.catalog import get_apps
from appvitals.clients import close_all
from appvitals.config import RESULTS_DIR, SOURCES

API = "http://127.0.0.1:8200/api"
PAGES = ("portfolio", "reliability", "compliance", "changes", "quality", "application", "record")
SLOW_PAGES = ("portfolio", "compliance", "quality")  # they read the data of all applications
REQUESTS = 50  # of each page
REFRESHES = 15
PAGE_SECONDS = 2
REFRESH_SECONDS = 60
COLLECT_SECONDS = 600
SHARE = 0.95


async def measure(client: httpx.AsyncClient, method: str, path: str, **options) -> float:
    """Seconds until the whole answer has arrived."""
    started = time.monotonic()
    answer = await client.request(method, f"{API}/{path}", **options)
    answer.raise_for_status()
    return time.monotonic() - started


async def find_records(client: httpx.AsyncClient) -> list[str]:
    """Addresses of open records."""
    actions = (await client.get(f"{API}/compliance")).json()["actions"]
    return [f"records/{item['app']}/{item['source']}/{item['record']}" for item in actions]


async def measure_pages(client: httpx.AsyncClient) -> dict[str, list[float]]:
    """All pages in turn, one after the other, like a person clicks."""
    app_ids = list(get_apps())
    records = await find_records(client)
    times = {page: [] for page in PAGES}
    for number in range(REQUESTS):
        paths = {page: page for page in PAGES}
        paths["application"] = f"apps/{app_ids[number % len(app_ids)]}"
        paths["record"] = records[number % len(records)]
        for page, path in paths.items():
            times[page].append(await measure(client, "GET", path))
    return times


async def measure_refreshes(client: httpx.AsyncClient) -> tuple[list[float], dict[str, list[float]]]:
    """Refresh applications. That empties the cache, so the page after it is the slowest case."""
    refreshes = []
    pages = {page: [] for page in SLOW_PAGES}
    for number, app_id in enumerate(list(get_apps())[:REFRESHES]):
        refreshes.append(await measure(client, "POST", f"apps/{app_id}/refresh", json={}))
        page = SLOW_PAGES[number % len(SLOW_PAGES)]
        pages[page].append(await measure(client, "GET", page))
    return refreshes, {f"{page}, without the cache": times for page, times in pages.items()}


async def collection_times() -> dict[str, float]:
    """Seconds of the latest complete collection of each source."""
    runs = await store.run_query(store.state, store.ALL_ITEMS, {}, partition_key="run")
    times = {}
    for run in sorted(runs, key=lambda run: run["started_at"]):
        if run["kind"] == "collection":
            source = run["id"].split("_")[0]  # such as "icm_20261227T100000"
            times[source] = run["seconds"]
    return times


def show(name: str, times: list[float], limit: float) -> dict:
    """One line. At least 95% must be fast enough, and at least one must have been measured."""
    fast = sum(seconds < limit for seconds in times)
    ok = len(times) > 0 and fast >= SHARE * len(times)
    slowest = max(times, default=0)
    print(f"{'ok' if ok else 'MISSED':7} {name}: {fast} of {len(times)} under {limit} s, slowest {slowest:.2f} s")
    return {"name": name, "ok": ok, "right": fast, "total": len(times), "slowest": round(slowest, 2)}


async def run() -> bool:
    """All measures of this part."""
    async with httpx.AsyncClient(timeout=120) as client:
        pages = await measure_pages(client)
        refreshes, first_pages = await measure_refreshes(client)
    collections = await collection_times()
    await close_all()

    measures = [show(name, times, PAGE_SECONDS) for name, times in {**pages, **first_pages}.items()]
    measures.append(show("Refresh of one application", refreshes, REFRESH_SECONDS))
    for source in SOURCES:
        times = [collections[source]] if source in collections else []
        measures.append(show(f"Collection of {source}", times, COLLECT_SECONDS))
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "speed.json").write_text(json.dumps(measures, indent=1) + "\n", encoding="utf-8")
    return all(measure["ok"] for measure in measures)


if __name__ == "__main__":
    try:
        all_met = asyncio.run(run())
    except httpx.ConnectError:
        sys.exit("Start the simulated servers and the backend first.")
    sys.exit(0 if all_met else 1)
