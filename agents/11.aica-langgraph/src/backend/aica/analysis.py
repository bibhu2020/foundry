"""The workflow that labels one conversation: analyze (AI), then validate (code).

Step 6 adds two more AI steps between them: feedback and leads, and the check of answers against their pages.
"""

import operator
import re
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from aica.clients import Usage, add_usage, ask, labeler
from aica.config import MIN_CONFIDENCE
from aica.leads import apply_consent
from aica.masking import MASK_TAGS, Masked
from aica.models import Analysis, Conversation, Labels, Message, Noticed
from aica.prompts import analyze_prompt
from aica.source import SUBJECTS

CONVERSATION_TAG = re.compile(r"</?conversation>", re.IGNORECASE)


@dataclass
class Result:
    """What the analysis of one conversation gives."""

    status: str  # "counted", "review" or "held"
    reason: str
    labels: Labels | None
    usage: Usage
    analysis: Analysis | None = None  # what the model said, only for the evaluation. Never saved


class State(TypedDict, total=False):
    """What the steps know. Each step returns only the fields that it sets."""

    subject: str  # what the bot covers
    messages: list[Message]  # masked
    companies: list[str]
    analysis: Analysis
    usages: Annotated[list[Usage], operator.add]  # each step adds its own
    status: str
    reason: str
    labels: Labels | None


def write_conversation(messages: list[Message]) -> str:
    """The conversation as the model reads it, one message per line."""
    lines = []
    for message in messages:
        # Otherwise a customer could write lines that look like messages of the bot, or end the conversation
        text = " / ".join(message.text.splitlines())
        while CONVERSATION_TAG.search(text):
            text = CONVERSATION_TAG.sub("", text)
        cites = f" (cites {', '.join(message.cited_pages)})" if message.cited_pages else ""
        lines.append(f"[{message.number}] {message.role}: {text}{cites}")
    return "<conversation>\n" + "\n".join(lines) + "\n</conversation>"


# --- steps ---


async def analyze_step(state: State) -> dict:
    """Let the model label the conversation, and look for personal data that masking has missed."""
    prompt = analyze_prompt(state["subject"])
    analysis, usage = await ask(labeler, Analysis, prompt, write_conversation(state["messages"]))
    return {"analysis": analysis, "usages": [usage]}


def make_labels(analysis: Analysis, companies: list[str]) -> Labels:
    """The labels as they are stored."""
    confidence = {}
    for name, value in analysis.confidence.model_dump().items():
        confidence[name] = min(max(value, 0.0), 1.0)
    labels = Labels(
        summary=analysis.summary,
        intent=analysis.intent,
        outcome=analysis.outcome,
        mood=analysis.mood,
        frustration=analysis.frustration,
        wrongly_declined=analysis.wrongly_declined,
        wrongly_redirected=analysis.wrongly_redirected,
        evidence=analysis.evidence.model_dump(),
        confidence=confidence,
        lowest_confidence=min(confidence.values()),
        feedback=[],
        buying=None,
        answers=None,
    )
    apply_consent(labels, companies)
    return labels


def is_only_a_tag(noticed: Noticed, messages: list[Message]) -> bool:
    """Whether this is a false alarm: the model reported a tag of ours, such as [PERSON], as personal data."""
    texts = [message.text for message in messages if message.number == noticed.message]
    if not texts or noticed.quote not in texts[0]:
        return False  # the model may have written [PERSON] instead of repeating a real name
    rest = noticed.quote
    for tag in MASK_TAGS:
        rest = rest.replace(tag, "")
    has_tag = rest != noticed.quote
    has_other_text = any(character.isalnum() for character in rest)
    return has_tag and not has_other_text


def validate_step(state: State) -> dict:
    """Decide in code whether the result counts, needs a review, or must be held back."""
    analysis = state["analysis"]
    noticed = [item for item in analysis.personal_data if not is_only_a_tag(item, state["messages"])]
    if noticed:
        first = noticed[0]
        reason = f"personal_data_noticed:{first.kind}:{first.message}"
        return {"status": "held", "reason": reason, "labels": None}

    labels = make_labels(analysis, state["companies"])
    known_numbers = {message.number for message in state["messages"]}
    used_numbers = {number for numbers in labels["evidence"].values() for number in numbers}
    reasons = []
    if labels["intent"] == "other":
        reasons.append("intent_other")
    if not used_numbers <= known_numbers:
        reasons.append("wrong_message_number")
    if labels["lowest_confidence"] < MIN_CONFIDENCE:
        reasons.append("low_confidence")
    return {"status": "review" if reasons else "counted", "reason": ",".join(reasons), "labels": labels}


# --- the workflow ---


def build_graph() -> CompiledStateGraph:
    """The steps and their order."""
    graph = StateGraph(State)
    graph.add_node("analyze", analyze_step)
    graph.add_node("validate", validate_step)
    graph.add_edge(START, "analyze")
    graph.add_edge("analyze", "validate")
    graph.add_edge("validate", END)
    return graph.compile()


GRAPH = build_graph()


async def analyze(conversation: Conversation, masked: Masked) -> Result:
    """Label one masked conversation. Raises UnusableAnswer if the model returns no usable answer."""
    state = await GRAPH.ainvoke(
        {
            "subject": SUBJECTS[conversation.bot],
            "messages": masked.messages,
            "companies": masked.companies,
            "usages": [],
        }
    )
    return Result(state["status"], state["reason"], state["labels"], add_usage(*state["usages"]), state["analysis"])
