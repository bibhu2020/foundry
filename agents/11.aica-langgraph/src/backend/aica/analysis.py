"""The workflow that labels one conversation.

analyze (AI) -> find_feedback_and_leads (AI) and check_answers (AI), if they are needed -> validate (code)
"""

import operator
import re
from dataclasses import dataclass
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from aica.catalog import load_page
from aica.clients import Usage, add_usage, ask, labeler
from aica.config import MAX_PAGE_TOKENS, MAX_PAGES, MIN_CONFIDENCE, count_tokens
from aica.leads import apply_consent, hide_missed_company
from aica.masking import MASK_TAGS, Masked
from aica.models import Analysis, Conversation, Extras, Labels, Message, Noticed, PageCheck
from aica.prompts import analyze_prompt, extras_prompt, pages_prompt
from aica.source import SUBJECTS

# <conversation>, </page> or <page address="...">: only our code may write these
OUR_TAGS = re.compile(r"</?(?:conversation|page)\b[^>]*>", re.IGNORECASE)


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
    may_contact: bool
    companies: list[str]
    analysis: Analysis
    extras: Extras  # missing if there is neither feedback nor buying interest
    pages: PageCheck  # missing if no answer cites a page
    given_pages: list[str]  # addresses of the pages that the model got
    not_checked: int  # answers without a readable page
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
        while OUR_TAGS.search(text):
            text = OUR_TAGS.sub("", text)
        cites = f" (cites {', '.join(message.cited_pages)})" if message.cited_pages else ""
        lines.append(f"[{message.number}] {message.role}: {text}{cites}")
    return "<conversation>\n" + "\n".join(lines) + "\n</conversation>"


# --- steps ---


async def analyze_step(state: State) -> dict:
    """Let the model label the conversation, and look for personal data that masking has missed."""
    prompt = analyze_prompt(state["subject"])
    analysis, usage = await ask(labeler, Analysis, prompt, write_conversation(state["messages"]))
    return {"analysis": analysis, "usages": [usage]}


def find_noticed(state: State) -> list[Noticed]:
    """The personal data that masking has missed, without false alarms."""
    return [item for item in state["analysis"].personal_data if not is_only_a_tag(item, state["messages"])]


def route(state: State) -> list[str]:
    """Which steps come after analyze. Two steps run at the same time."""
    if find_noticed(state):
        return ["validate"]  # held back, so more results aren't worth their cost
    steps = []
    if state["analysis"].has_feedback or state["analysis"].has_buying_interest:
        steps.append("find_feedback_and_leads")
    if any(message.role == "bot" and message.cited_pages for message in state["messages"]):
        steps.append("check_answers")
    return steps or ["validate"]


async def find_feedback_and_leads_step(state: State) -> dict:
    """Let the model find product feedback and buying signals."""
    extras, usage = await ask(labeler, Extras, extras_prompt(), write_conversation(state["messages"]))
    return {"extras": extras, "usages": [usage]}


def read_pages(answers: list[Message]) -> dict[str, str]:
    """The text of the first MAX_PAGES cited pages, by address. Without those that are missing or too long."""
    cited = []
    for answer in answers:
        for address in answer.cited_pages:
            if address not in cited:
                cited.append(address)
    pages = {}
    for address in cited[:MAX_PAGES]:
        text = load_page(address)
        if text and count_tokens(text) <= MAX_PAGE_TOKENS:
            pages[address] = text
    return pages


async def check_answers_step(state: State) -> dict:
    """Let the model compare the bot's answers with the pages that they cite."""
    answers = [message for message in state["messages"] if message.role == "bot" and message.cited_pages]
    pages = read_pages(answers)
    not_checked = 0
    for answer in answers:
        if not any(address in pages for address in answer.cited_pages):
            not_checked += 1
    found = {"given_pages": list(pages), "not_checked": not_checked}
    if not pages:
        return found | {"pages": PageCheck(claims_checked=0, unsupported=[], missing_topics=[])}

    parts = [write_conversation(state["messages"])]
    for address, text in pages.items():
        parts.append(f'<page address="{address}">\n{text}\n</page>')
    checked, usage = await ask(labeler, PageCheck, pages_prompt(), "\n\n".join(parts))
    return found | {"pages": checked, "usages": [usage]}


def clamp(confidence: float) -> float:
    """The model isn't forced to stay between 0 and 1."""
    return min(max(confidence, 0.0), 1.0)


def make_items(found: list) -> list[dict]:
    """Feedback, claims or topics as they are stored."""
    items = []
    for item in found:
        items.append(item.model_dump() | {"confidence": clamp(item.confidence)})
    return items


def make_answers(state: State) -> dict | None:
    """The result of the page check as it is stored. None if no answer cites a page."""
    if "pages" not in state:
        return None
    pages = state["pages"]
    known = [claim for claim in pages.unsupported if claim.page in state["given_pages"]]
    return {
        "claims_checked": pages.claims_checked,
        "not_checked": state["not_checked"],
        "unsupported": make_items(known),
        "missing_topics": make_items(pages.missing_topics),
    }


def make_labels(state: State) -> Labels:
    """The labels as they are stored."""
    analysis = state["analysis"]
    confidence = {}
    for name, value in analysis.confidence.model_dump().items():
        confidence[name] = clamp(value)
    feedback = []
    buying = None
    if "extras" in state:
        feedback = make_items(state["extras"].feedback)
        if state["extras"].buying:
            [buying] = make_items([state["extras"].buying])
    answers = make_answers(state)

    all_confidences = list(confidence.values()) + [item["confidence"] for item in feedback]
    if buying:
        all_confidences.append(buying["confidence"])
    if answers:
        all_confidences += [item["confidence"] for item in answers["unsupported"] + answers["missing_topics"]]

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
        lowest_confidence=min(all_confidences),
        feedback=feedback,
        buying=buying,
        answers=answers,
    )
    apply_consent(labels, state["may_contact"], state["companies"])
    return labels


def has_wrong_number(labels: Labels, state: State) -> bool:
    """Whether the model named a message that doesn't exist, or a page that it didn't get."""
    used = [number for numbers in labels["evidence"].values() for number in numbers]
    for item in labels["feedback"]:
        used += item["messages"]
    if labels["buying"]:
        used += labels["buying"]["messages"]
    if labels["answers"]:
        used += [claim["message"] for claim in labels["answers"]["unsupported"]]
        if len(labels["answers"]["unsupported"]) < len(state["pages"].unsupported):
            return True  # a claim about another page was dropped
    known = {message.number for message in state["messages"]}
    return not set(used) <= known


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
    noticed = find_noticed(state)
    if noticed:
        first = noticed[0]
        reason = f"personal_data_noticed:{first.kind}:{first.message}"
        return {"status": "held", "reason": reason, "labels": None}

    labels = make_labels(state)
    reasons = []
    if labels["intent"] == "other":
        reasons.append("intent_other")
    if has_wrong_number(labels, state):
        reasons.append("wrong_message_number")
    if labels["lowest_confidence"] < MIN_CONFIDENCE:
        reasons.append("low_confidence")
    return {"status": "review" if reasons else "counted", "reason": ",".join(reasons), "labels": labels}


# --- the workflow ---


def build_graph() -> CompiledStateGraph:
    """The steps and their order."""
    graph = StateGraph(State)
    graph.add_node("analyze", analyze_step)
    graph.add_node("find_feedback_and_leads", find_feedback_and_leads_step)
    graph.add_node("check_answers", check_answers_step)
    graph.add_node("validate", validate_step)
    graph.add_edge(START, "analyze")
    graph.add_conditional_edges("analyze", route, ["find_feedback_and_leads", "check_answers", "validate"])
    graph.add_edge("find_feedback_and_leads", "validate")
    graph.add_edge("check_answers", "validate")
    graph.add_edge("validate", END)
    return graph.compile()


GRAPH = build_graph()


async def analyze(conversation: Conversation, masked: Masked) -> Result:
    """Label one masked conversation. Raises UnusableAnswer if the model returns no usable answer.

    Also removes a company from `masked.messages` that masking has missed, if there is no consent.
    """
    state = await GRAPH.ainvoke(
        {
            "subject": SUBJECTS[conversation.bot],
            "messages": masked.messages,
            "may_contact": conversation.may_contact,
            "companies": masked.companies,
            "usages": [],
        }
    )
    if "extras" in state and state["extras"].buying:
        buying = state["extras"].buying.model_dump()
        masked.messages = hide_missed_company(masked.messages, buying, conversation.may_contact)
    return Result(state["status"], state["reason"], state["labels"], add_usage(*state["usages"]), state["analysis"])
