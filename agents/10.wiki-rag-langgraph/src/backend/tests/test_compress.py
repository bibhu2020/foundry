"""Tests for shortening a long conversation."""

import asyncio

import pytest
from langchain_core.messages import AIMessage
from openai import OpenAIError
from srebuddy import store
from srebuddy.workflow import compress

LONG_TEXT = "The gateway is down. " * 200  # about 1,000 tokens


def make_turns(count: int, answer: str = "short") -> list[dict]:
    return [{"id": f"turn{number}", "question": f"question {number}", "answer": answer} for number in range(count)]


def needs_compression(turns: list[dict], saved: bool = True, history_available: bool = True) -> bool:
    """Whether the conversation is too long after the last of these turns."""
    state = {**turns[-1], "recent_turns": turns[:-1], "saved": saved, "history_available": history_available}
    return compress.needs_compression(state)


def test_more_than_8_turns_or_4000_tokens_are_too_long():
    assert not needs_compression(make_turns(8))
    assert needs_compression(make_turns(9))
    assert not needs_compression(make_turns(3, LONG_TEXT))
    assert needs_compression(make_turns(4, LONG_TEXT + "The gateway is down. " * 10))


def test_nothing_is_compressed_if_the_history_is_incomplete():
    assert not needs_compression(make_turns(9), saved=False)
    assert not needs_compression(make_turns(9), history_available=False)


def test_the_latest_4_turns_stay():
    old_turns, latest_turns = compress.divide(make_turns(9))
    assert [turn["id"] for turn in latest_turns] == ["turn5", "turn6", "turn7", "turn8"]
    assert len(old_turns) == 5


def test_fewer_turns_stay_if_they_are_long_but_always_one():
    old_turns, latest_turns = compress.divide(make_turns(5, LONG_TEXT))
    assert (len(old_turns), len(latest_turns)) == (4, 1)
    old_turns, latest_turns = compress.divide(make_turns(2, LONG_TEXT * 5))
    assert (len(old_turns), len(latest_turns)) == (1, 1)
    assert compress.divide([]) == ([], [])


# --- the whole step ---


class FakeChat:
    """Writes the given summary, or fails with the given error."""

    def __init__(self, summary="", status="completed", error=None):
        self.summary = summary
        self.status = status
        self.error = error
        self.prompt = ""

    async def ainvoke(self, messages):
        self.prompt = str(messages)
        if self.error:
            raise self.error
        return AIMessage(self.summary, response_metadata={"status": self.status})


@pytest.fixture
def saved(monkeypatch):
    """A conversation with 9 turns. The list gets what is saved."""
    saved = []

    async def load_conversation(user_id, conversation_id):
        return {"summary": "the old summary"}, make_turns(9)

    async def save_summary(user_id, conversation, summary, covered_turn_ids):
        saved.append((summary, covered_turn_ids))
        return True

    monkeypatch.setattr(store, "load_conversation", load_conversation)
    monkeypatch.setattr(store, "save_summary", save_summary)
    return saved


def run(monkeypatch, chat: FakeChat) -> None:
    monkeypatch.setattr(compress, "chat", chat)
    asyncio.run(compress.compress_conversation("me", "conversation"))


def test_the_summary_replaces_the_older_turns(monkeypatch, saved):
    chat = FakeChat("a new summary")
    run(monkeypatch, chat)
    assert saved == [("a new summary", ["turn0", "turn1", "turn2", "turn3", "turn4"])]
    assert "the old summary" in chat.prompt
    assert "question 4" in chat.prompt
    assert "question 5" not in chat.prompt


@pytest.mark.parametrize(
    "chat",
    [
        FakeChat(""),
        FakeChat("  "),
        FakeChat("cut o", status="incomplete"),
        FakeChat(LONG_TEXT),
        FakeChat(error=OpenAIError("down")),
    ],
    ids=["empty", "only spaces", "cut off", "too long", "model error"],
)
def test_nothing_is_deleted_without_a_usable_summary(monkeypatch, saved, chat):
    run(monkeypatch, chat)
    assert saved == []
