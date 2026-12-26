"""Shortens a long conversation: a summary replaces its older turns."""

import logging

from openai import OpenAIError

from srebuddy import store
from srebuddy.clients import chat
from srebuddy.config import (
    COMPRESS_AFTER_TOKENS,
    COMPRESS_AFTER_TURNS,
    KEEP_TOKENS,
    KEEP_TURNS,
    SUMMARY_MAX_TOKENS,
    count_tokens,
)
from srebuddy.models import Turn
from srebuddy.workflow.prompts import COMPRESS_PROMPT

log = logging.getLogger(__name__)


def write_history(summary: str, turns: list[Turn]) -> str:
    """The conversation as text for a prompt."""
    lines = []
    if summary:
        lines.append(f"Summary of earlier messages: {summary}")
    for turn in turns:
        lines.append(f"Engineer: {turn['question']}")
        lines.append(f"SREBuddy: {turn['answer']}")
    history = "\n".join(lines)
    return f"<conversation>\n{history}\n</conversation>"


def count_turn_tokens(turns: list[Turn]) -> int:
    """The length of the turns in model tokens."""
    return sum(count_tokens(turn["question"]) + count_tokens(turn["answer"]) for turn in turns)


def keep_newest(turns: list[Turn], max_turns: int, max_tokens: int) -> list[Turn]:
    """The newest turns that fit within both limits, but always at least one."""
    count = min(len(turns), 1)
    while count < min(len(turns), max_turns) and count_turn_tokens(turns[-count - 1 :]) <= max_tokens:
        count += 1
    return turns[len(turns) - count :]


def needs_compression(state: dict) -> bool:
    """Whether the conversation has become too long, with the turn that was just saved."""
    if not state["saved"] or not state["history_available"]:
        return False
    new_turn = {"question": state["question"], "answer": state["answer"]}
    turns = [*state["recent_turns"], new_turn]
    return len(turns) > COMPRESS_AFTER_TURNS or count_turn_tokens(turns) > COMPRESS_AFTER_TOKENS


async def compress_conversation(user_id: str, conversation_id: str) -> None:
    """Replace the older turns with a summary. If anything goes wrong, all turns stay."""
    conversation, turns = await store.load_conversation(user_id, conversation_id)  # fresh, with a current etag
    old_turns, latest_turns = divide(turns)
    if not conversation or not old_turns:
        return
    summary = await summarize(conversation["summary"], old_turns)
    if not summary:
        return  # tried again after the next answer
    saved = await store.save_summary(user_id, conversation, summary, [turn["id"] for turn in old_turns])
    log.info(
        "compressed=%s turns=%d->%d tokens=%d->%d",
        saved,
        len(turns),
        len(latest_turns),
        count_turn_tokens(old_turns),
        count_tokens(summary),
    )


def divide(turns: list[Turn]) -> tuple[list[Turn], list[Turn]]:
    """The older turns, which go into the summary, and the latest ones, which stay."""
    latest_turns = keep_newest(turns, KEEP_TURNS, KEEP_TOKENS)
    old_turns = turns[: len(turns) - len(latest_turns)]
    return old_turns, latest_turns


async def summarize(old_summary: str, old_turns: list[Turn]) -> str:
    """A new summary of the old one and these turns, or "" if the model didn't write a usable one."""
    try:
        reply = await chat.ainvoke([("system", COMPRESS_PROMPT), ("human", write_history(old_summary, old_turns))])
    except OpenAIError as error:
        log.warning("compression failed: %s", type(error).__name__)
        return ""
    was_cut_off = reply.response_metadata.get("status") != "completed"
    if was_cut_off or count_tokens(reply.text) > SUMMARY_MAX_TOKENS * 1.2:
        log.warning("compression failed: the summary was cut off or too long")
        return ""
    if not reply.text.strip():
        log.warning("compression failed: the summary was empty")
        return ""
    return reply.text.strip()
