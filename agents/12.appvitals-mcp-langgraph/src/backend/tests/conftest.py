"""Tests use no Azure services: these made-up settings win over the real ones in .env."""

import os

os.environ["FOUNDRY_PROJECT_ENDPOINT"] = "https://test.invalid"
os.environ["FOUNDRY_CHAT_MODEL_DEPLOYMENT"] = "test"
os.environ["FOUNDRY_JUDGE_MODEL_DEPLOYMENT"] = "test"
os.environ["AZURE_COSMOS_ENDPOINT"] = "https://test.invalid"
os.environ["AZURE_COSMOS_DATABASE"] = "test"
os.environ["APPVITALS_ROLE"] = "everyone"

from datetime import UTC, datetime

import pytest
from appvitals import store
from simulated.memory import PARTITION_KEYS, use_memory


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
    for name in PARTITION_KEYS:
        monkeypatch.setattr(store, name, getattr(store, name))  # remembers the original
    monkeypatch.setattr(store, "lock_until", None)
    return use_memory()
