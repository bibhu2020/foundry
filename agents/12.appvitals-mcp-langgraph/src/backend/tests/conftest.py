"""Tests use no Azure services: these made-up settings win over the real ones in .env."""

import os

os.environ["FOUNDRY_PROJECT_ENDPOINT"] = "https://test.invalid"
os.environ["FOUNDRY_CHAT_MODEL_DEPLOYMENT"] = "test"
os.environ["FOUNDRY_JUDGE_MODEL_DEPLOYMENT"] = "test"
os.environ["AZURE_COSMOS_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_COSMOS_DATABASE"] = "test"
os.environ["APPVITALS_ROLE"] = "everyone"

import asyncio
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest
from appvitals import api, collect, facts, reports, schedule, scoring, store, views
from appvitals.catalog import App
from simulated.memory import use_memory


class Clock:
    """The time in a test. Change `time` to let it pass."""

    def __init__(self):
        self.time = datetime(2026, 12, 27, 12, tzinfo=UTC)

    def now(self):
        return self.time


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(store, "now", clock.now)
    return clock


@pytest.fixture
def containers(monkeypatch):
    """Empty containers in memory, by name. Afterwards the store has its own ones again."""
    for name in store.PARTITION_KEYS:
        monkeypatch.setattr(store, name, getattr(store, name))  # remembers the original
    monkeypatch.setattr(store, "lock_until", None)
    return use_memory()


@pytest.fixture
def two_apps(containers, clock, monkeypatch):
    """Two applications, "a" with all sources and "b" without web, and nothing left over from other tests."""
    apps = {}
    for app_id in ("a", "b"):
        source_ids = {source: [f"{app_id}-{source}"] for source in ("icm", "slo", "ado", "s360", "governance", "web")}
        apps[app_id] = App(app_id, app_id.upper(), "Org", "Team", 1, source_ids)
    apps["b"].source_ids["web"] = None
    for module in (api, collect, facts, reports, schedule, scoring, views):
        monkeypatch.setattr(module, "get_apps", lambda: apps)
    monkeypatch.setattr(views, "cache", {})
    monkeypatch.setattr(schedule, "tasks", {})
    monkeypatch.setattr(schedule, "last_day", None)
    monkeypatch.setattr(schedule, "reports_started_at", None)
    monkeypatch.setattr(scoring, "last_statuses", {})
    monkeypatch.setattr(collect, "source_locks", defaultdict(asyncio.Lock))
    monkeypatch.setattr(collect, "refreshing", set())
    return apps


RECORDS = {
    "icm": [
        {
            "id": "7",
            "severity": 1,
            "title": "Restart after cve 2099 10002",
            "cause": "Certificate",
            "created_at": "2026-12-26T10:00:00+00:00",
            "mitigated_at": None,
        }
    ],
    "slo": [],
    "ado": [
        {"id": "1", "title": "Open", "opened_at": "2026-12-01T00:00:00+00:00", "closed_at": None, "sla_at": None},
        {
            "id": "2",
            "title": "Closed",
            "opened_at": "2026-12-01T00:00:00+00:00",
            "closed_at": "2026-12-02T00:00:00+00:00",
            "sla_at": "2026-12-03T00:00:00+00:00",
        },
    ],
    "s360": [
        {"id": "S1", "title": "Rotate keys", "severity": "high", "due_at": "2026-12-26T00:00:00+00:00"},
        {"id": "S2", "title": "Update image", "severity": "medium", "due_at": "2027-01-01T00:00:00+00:00"},
        {"id": "S3", "title": "Remove user", "severity": "low", "due_at": "2027-03-01T00:00:00+00:00"},
    ],
    "governance": [
        {
            "id": "GA-1",
            "repository": "a-secret-repo",
            "tool": "Dependabot",
            "title": "Hole in parser",
            "severity": "critical",
            "cve": "CVE-2099-10001",
            "fix_by": "2026-12-20T00:00:00+00:00",
        }
    ],
    "web": [
        {
            "id": "a.example/shop",
            "scanned_on": "2026-12-26",
            "items": [
                {
                    "id": "W1",
                    "type": "accessibility",
                    "severity": "high",
                    "title": "No label",
                    "first_seen": "2026-12-20",
                }
            ],
        }
    ],
}


async def fill_sources(app_ids: list[str], records: dict[str, list[dict]], moment: datetime) -> None:
    """Save these records as if all sources were read at this moment."""
    for source, found in records.items():
        state = await store.read_source_state(source)
        state["completed_at"] = moment.isoformat()
        for app_id in app_ids:
            collection = f"{source}_{moment:%Y%m%d}"
            snapshot = {"id": collection, "app_id": app_id, "source": source, "collection": collection}
            snapshot |= {"status": "used", "collected_at": moment.isoformat(), "used_from": moment.isoformat()}
            await store.save_snapshot({**snapshot, "records": found, "hash": "x", "count": len(found)})
            state["apps"][app_id] = {
                "read_at": moment.isoformat(),
                "saved_on": moment.date().isoformat(),
                "hash": "x",
                "count": len(found),
            }
        await store.save_source_state(state)


@pytest.fixture
def filled(two_apps, clock):
    """A week ago both applications had no problems. Today "a" has some."""
    nothing = {source: [] for source in RECORDS}
    today = clock.time

    async def fill():
        clock.time = today - timedelta(days=7)
        await store.take_lock()
        await fill_sources(["a", "b"], nothing, clock.time)
        await scoring.update_results(["a", "b"], clock.time)
        clock.time = today
        await store.take_lock()
        await fill_sources(["b"], nothing, clock.time)
        await fill_sources(["a"], RECORDS, clock.time)
        await scoring.update_results(["a", "b"], clock.time)

    asyncio.run(fill())
    return two_apps
