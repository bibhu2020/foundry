"""Tests for saving conversations when something else changes them at the same time."""

import asyncio

import pytest
from azure.cosmos.exceptions import CosmosBatchOperationError, CosmosResourceNotFoundError
from srebuddy import store

TURN = {"id": "answer1", "question": "Why?", "outcome": "answered", "code_version": "abc"}


class FakeConversations:
    """Holds one conversation or none. The first batches fail with the given status codes."""

    def __init__(self, conversation, failures):
        self.conversation = conversation
        self.failures = failures
        self.batches = []

    async def read_item(self, id, partition_key):
        if not self.conversation:
            raise CosmosResourceNotFoundError
        return {**self.conversation, "counts": {}}

    async def execute_item_batch(self, operations, partition_key):
        self.batches.append(operations)
        if self.failures:
            raise CosmosBatchOperationError(headers={}, status_code=self.failures.pop(0), message="")


def use(monkeypatch, conversation=None, failures=()) -> FakeConversations:
    fake = FakeConversations(conversation, list(failures))
    monkeypatch.setattr(store, "conversations", fake)
    return fake


def save_turn() -> None:
    asyncio.run(store.save_turn("me", "c1", TURN))


def test_the_first_turn_creates_the_conversation(monkeypatch):
    fake = use(monkeypatch)
    save_turn()
    (_, (turn,)), (operation, (conversation,)) = fake.batches[0]
    assert turn["number"] == 1
    assert operation == "create"
    assert conversation["title"] == "Why?"
    assert conversation["counts"] == {"answered": {"abc": 1}}


def test_a_turn_is_saved_again_if_another_tab_was_faster(monkeypatch):
    fake = use(monkeypatch, {"turn_count": 4, "_etag": "e"}, failures=[412, 409])
    save_turn()
    assert len(fake.batches) == 3
    turn = fake.batches[2][0][1][0]
    assert turn["number"] == 5
    assert fake.batches[2][1][2] == {"if_match_etag": "e"}


@pytest.mark.parametrize(("failures", "attempts"), [([412, 412, 412], 3), ([500], 1)])
def test_saving_gives_up_after_3_attempts_or_another_error(monkeypatch, failures, attempts):
    fake = use(monkeypatch, {"turn_count": 4, "_etag": "e"}, failures)
    with pytest.raises(CosmosBatchOperationError):
        save_turn()
    assert len(fake.batches) == attempts


@pytest.mark.parametrize(("failures", "expected"), [([], True), ([412], False), ([404], False)])
def test_a_summary_is_not_saved_if_the_conversation_has_changed(monkeypatch, failures, expected):
    fake = use(monkeypatch, failures=failures)
    conversation = {"conversation_id": "c1", "_etag": "e", "summary": ""}
    assert asyncio.run(store.save_summary("me", conversation, "new", ["t1", "t2"])) is expected
    replace, *deletes = fake.batches[0]
    assert replace[2] == {"if_match_etag": "e"}
    assert deletes == [("delete", ("t1",)), ("delete", ("t2",))]
