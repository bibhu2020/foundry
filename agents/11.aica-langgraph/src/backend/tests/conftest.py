"""Tests use no Azure services: these made-up settings win over the real ones in .env."""

import os

os.environ["FOUNDRY_PROJECT_ENDPOINT"] = "https://test.invalid"
os.environ["FOUNDRY_CHAT_MODEL_DEPLOYMENT"] = "test"
os.environ["FOUNDRY_JUDGE_MODEL_DEPLOYMENT"] = "test"
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_COSMOS_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_COSMOS_DATABASE"] = "test"

from datetime import UTC, datetime

import pytest
from aica import source, store

from tests.fakes import FakeContainer


class Clock:
    """The time in a test. Change `time` to let it pass."""

    def __init__(self):
        self.time = datetime(2026, 12, 21, 12, tzinfo=UTC)

    def now(self):
        return self.time


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(store, "now", clock.now)
    return clock


@pytest.fixture
def containers(monkeypatch):
    """Empty containers in memory, by name."""
    found = {
        "source": FakeContainer("bot"),
        "conversations": FakeContainer("conversation_key"),
        "runs": FakeContainer("scope"),
        "reports": FakeContainer("year"),
        "ratings": FakeContainer("user_id"),
    }
    monkeypatch.setattr(source, "container", found["source"])
    for name in ("conversations", "runs", "reports", "ratings"):
        monkeypatch.setattr(store, name, found[name])
    return found
