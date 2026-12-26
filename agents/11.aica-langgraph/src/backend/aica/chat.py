"""The chat for managers: a model chooses filters, code finds and counts, a model writes, and code checks the text."""

import re
from datetime import datetime, timedelta
from typing import Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel

from aica import store
from aica.catalog import PRODUCT_NAMES
from aica.checks import MARKS, Written, numbers_in, problems, write_checked
from aica.clients import ask, chat
from aica.config import CHAT_HISTORY, CHAT_MAX_CONVERSATIONS, KEEP_DAYS
from aica.figures import compare, compute, previous, week_of, week_start
from aica.models import FeedbackType, Intent, Mood, Outcome, Product
from aica.prompts import chat_prompt, understand_prompt
from aica.reports import describe_changes, describe_findings, names_with_digits, show_name, with_names, without_keys
from aica.source import BOTS

WEEKS_IN_TABLE = 13  # as long as conversations are kept

NOT_ABOUT = (
    "I can only answer questions about the analyzed conversations, for example: "
    "Which products got the most complaints last week?"
)
NOTHING_FOUND = "The data has no answer to this. I looked at {weeks} with these filters: {filters}."
CHECK_FAILED = "I couldn't write a reliable answer. Here are the figures and the conversations."
WEEK_NOT_OVER = "This week isn't over. It is compared with the same days of last week."
OLD_WEEK = "Single conversations from {weeks} are no longer available."
MARK = re.compile(r"\bC\d+\b")  # C1

Flag = Literal["wrongly_declined", "wrongly_redirected", "buying_interest", "unsupported_claims", "high_frustration"]


class Filters(BaseModel):
    """What a question is about. An empty list means all."""

    about_conversations: bool
    weeks: list[str]  # such as "2026-W52"
    compare_with: list[str]
    bots: list[Literal[*BOTS]]
    intents: list[Intent]
    outcomes: list[Outcome]
    moods: list[Mood]
    products: list[Product]
    feedback_types: list[FeedbackType]
    only: list[Flag]
    search_words: list[str]


class State(TypedDict, total=False):
    """What the steps pass on."""

    question: str
    history: list[dict]  # question and answer
    filters: Filters
    chosen: list[dict]  # the records that the writer reads
    paragraphs: list[dict]  # text and keys
    figures: dict | None
    notes: list[str]


# --- weeks ---


def show_week(week: str) -> str:
    """The dates of a week, for texts that code writes: "14 Dec to 20 Dec 2026"."""
    start = week_start(week)
    end = start + timedelta(days=6)
    return f"{start.day} {start:%b} to {end.day} {end:%b %Y}"


def name_week(week: str) -> str:
    """A week for the model, without dates, because their numbers aren't figures."""
    current = week_of(store.now())
    if week == current:
        return f"{week} (this week, not over)"
    if week == previous(current):
        return f"{week} (last week, complete)"
    return week


def is_old(week: str) -> bool:
    """Whether conversations of this week have expired already. Even a part of them would give wrong figures."""
    return week_start(week) < (store.now() - timedelta(days=KEEP_DAYS)).date()


async def known_weeks() -> list[str]:
    """The weeks that a question can be about, newest first."""
    current = week_of(store.now())
    weeks = [previous(current, number) for number in range(WEEKS_IN_TABLE)]
    older = [report["id"] for report in await store.list_reports() if report["id"] < weeks[-1]]
    return weeks + older


# --- understand ---


def show_history(history: list[dict]) -> list[str]:
    """The earlier questions and answers as the model reads them."""
    lines = []
    for turn in history[-CHAT_HISTORY:]:
        lines += [f"Earlier question: {turn['question']}", f"Earlier answer: {turn['answer']}"]
    return lines


async def understand_step(state: State) -> State:
    """Turn the question into filters. Weeks that the model made up are dropped."""
    weeks = await known_weeks()
    lines = [f"Today: {store.now():%A, %Y-%m-%d}", "Weeks:"]
    for week in weeks:
        lines.append(f"- {name_week(week)}: {week_start(week)} to {week_start(week) + timedelta(days=6)}")
    lines += ["", *show_history(state["history"]), f"Question: {state['question']}"]
    filters, _ = await ask(chat, Filters, understand_prompt(), "\n".join(lines))

    filters.weeks = sorted(set(filters.weeks) & set(weeks))
    if not filters.weeks:
        filters.weeks = [previous(weeks[0]), weeks[0]]
    filters.compare_with = sorted((set(filters.compare_with) & set(weeks)) - set(filters.weeks))
    if not filters.about_conversations:
        return {"filters": filters, "paragraphs": [{"text": NOT_ABOUT, "keys": []}], "chosen": []}
    return {"filters": filters}


# --- find ---


def matches_product(labels: dict, filters: Filters) -> bool:
    """Whether the conversation is about one of the products, and has the wanted type of feedback about it."""
    if filters.feedback_types:
        for item in labels["feedback"]:
            has_product = not filters.products or item["product"] in filters.products
            if has_product and item["type"] in filters.feedback_types:
                return True
        return False
    if not filters.products:
        return True
    found = [item["product"] for item in labels["feedback"]]
    if labels["answers"]:
        found += [missing["product"] for missing in labels["answers"]["missing_topics"]]
    if labels["buying"]:
        found.append(labels["buying"]["product"])
    return any(product in filters.products for product in found)


def matches(record: dict, filters: Filters) -> bool:
    """Whether a counted record fits all filters except the weeks."""
    labels = record["labels"]
    flags = {
        "wrongly_declined": labels["wrongly_declined"],
        "wrongly_redirected": labels["wrongly_redirected"],
        "buying_interest": bool(labels["buying"]),
        "unsupported_claims": bool(labels["answers"] and labels["answers"]["unsupported"]),
        "high_frustration": labels["frustration"] == "high",
    }
    return (
        (not filters.bots or record["bot"] in filters.bots)
        and (not filters.intents or labels["intent"] in filters.intents)
        and (not filters.outcomes or labels["outcome"] in filters.outcomes)
        and (not filters.moods or labels["mood"] in filters.moods)
        and matches_product(labels, filters)
        and all(flags[name] for name in filters.only)
    )


def count_words(record: dict, words: list[str]) -> int:
    """How many of the search words stand in the summary."""
    summary = record["labels"]["summary"].lower()
    return sum(word.lower() in summary for word in words)


def choose(records: list[dict], words: list[str]) -> list[dict]:
    """The conversations for the text: most search words first, then the newest."""
    newest_first = sorted(records, key=lambda record: record["ended_at"], reverse=True)
    most_words_first = sorted(newest_first, key=lambda record: count_words(record, words), reverse=True)
    return most_words_first[:CHAT_MAX_CONVERSATIONS]


def describe_filters(filters: Filters) -> str:
    """The filters in words."""
    parts = [show_name(bot) for bot in filters.bots]
    parts += [PRODUCT_NAMES[product] for product in filters.products]
    for values in (filters.intents, filters.outcomes, filters.moods, filters.feedback_types, filters.only):
        parts += [value.replace("_", " ") for value in values]
    return ", ".join(parts) or "none"


async def read_old_weeks(weeks: list[str], filters: Filters) -> list[dict]:
    """The figures in the reports of these weeks. They only know the bots, so no other filter can be used."""
    others = [filters.intents, filters.outcomes, filters.moods, filters.products, filters.feedback_types, filters.only]
    if any(others):
        return []
    found = []
    for week in weeks:
        report = await store.read_report(week)
        if report:
            figures = report["figures"]
            if filters.bots:
                figures = {bot: figures[bot] for bot in filters.bots if bot in figures}
            found.append({"week": week, "figures": figures})
    return found


async def find_step(state: State) -> State:
    """Filter, count and compare the results that count in reports."""
    filters = state["filters"]
    notes = []
    old = [week for week in filters.compare_with + filters.weeks if is_old(week)]
    weeks = [week for week in filters.weeks if week not in old]
    compare_with = [week for week in filters.compare_with if week not in old]

    records = await store.list_records(weeks + compare_with, BOTS)
    records = [record for record in records if record["status"] == "counted" and matches(record, filters)]
    now = store.now()
    if filters.weeks == [week_of(now)] and filters.compare_with == [previous(week_of(now))]:
        same_time = now - timedelta(weeks=1)
        records = [r for r in records if r["week"] in weeks or datetime.fromisoformat(r["ended_at"]) <= same_time]
        notes.append(WEEK_NOT_OVER)
    of_period = [record for record in records if record["week"] in weeks]
    of_before = [record for record in records if record["week"] in compare_with]

    old_weeks = await read_old_weeks(old, filters)
    if old:
        notes.append(OLD_WEEK.format(weeks=", ".join(show_week(week) for week in old)))
    if not records and not old_weeks:
        shown = ", ".join(show_week(week) for week in filters.compare_with + filters.weeks)
        text = NOTHING_FOUND.format(weeks=shown, filters=describe_filters(filters))
        return {"paragraphs": [{"text": text, "keys": []}], "chosen": [], "notes": notes}

    period = compute(of_period)
    by_week = {}
    for week in compare_with + weeks:
        by_week[week] = sum(record["week"] == week for record in records)
    figures = {
        "weeks": [show_week(week) for week in filters.weeks],
        "compare_with": [show_week(week) for week in filters.compare_with],
        "filters": describe_filters(filters),
        "matching": {"period": len(of_period), "before": len(of_before), "by_week": by_week},
        "with_search_words": sum(count_words(record, filters.search_words) > 0 for record in of_period),
        "period": period,
        "changes": compare(period, compute(of_before)) if compare_with and not old else None,
        "old_weeks": old_weeks,
    }
    return {"figures": figures, "notes": notes, "chosen": choose(records, filters.search_words)}


# --- write ---


def describe_record(number: int, record: dict) -> str:
    """One conversation as the writer reads it."""
    labels = record["labels"]
    line = (
        f"C{number} ({show_name(record['bot'])}, week {record['week']}, intent {labels['intent']}, "
        f"outcome {labels['outcome']}, mood {labels['mood']}, frustration {labels['frustration']}): {labels['summary']}"
    )
    found = describe_findings("product_feedback", labels) + describe_findings("content_gaps", labels)
    for flag in ("wrongly_declined", "wrongly_redirected"):
        if labels[flag]:
            found.append(flag.replace("_", " "))
    if labels["buying"]:
        signals = ", ".join(labels["buying"]["signals"]).replace("_", " ")
        found.append(f"interested in buying {PRODUCT_NAMES[labels['buying']['product']]}: {signals}")
        if labels["buying"]["competitors"]:
            found.append(f"competitors: {', '.join(labels['buying']['competitors'])}")
    if found:
        line += f" Found: {'; '.join(found)}"
    return line


def make_material(state: State) -> str:
    """Everything that the writer may use."""
    filters = state["filters"]
    figures = state["figures"]
    matching = figures["matching"]
    lines = [*show_history(state["history"]), f"Question: {state['question']}", ""]
    lines.append(f"Weeks: {', '.join(name_week(week) for week in filters.weeks)}")
    if filters.compare_with:
        lines.append(f"Compared with: {', '.join(name_week(week) for week in filters.compare_with)}")
    lines.append(f"Filters: {figures['filters']}. All figures count only conversations that match them.")
    lines += [f"Note: {note}" for note in state["notes"]]
    if matching["by_week"]:
        lines += ["", f"Matching conversations: {matching['period']}"]
        if filters.compare_with:
            lines.append(f"Matching conversations in the weeks before: {matching['before']}")
        for week, count in matching["by_week"].items():
            lines.append(f"Matching conversations in {name_week(week)}: {count}")
        if filters.search_words:
            words = ", ".join(filters.search_words)
            lines.append(
                f"Of the {matching['period']}, summaries with a word of ({words}): {figures['with_search_words']}"
            )
        lines += ["All figures:", with_names(figures["period"])]
    if figures["changes"]:
        lines.append('Change. Counts are more or fewer, such as "3 fewer". Only percentages are in points:')
        lines += [*describe_changes(figures["changes"]), with_names(figures["changes"])]
    for old in figures["old_weeks"]:
        lines += [f"Figures of {old['week']} from its report:", with_names(old["figures"])]
    lines += ["", "Conversations:"]
    lines += [describe_record(number, record) for number, record in enumerate(state["chosen"], start=1)]
    return "\n".join(lines)


def allowed_names(filters: Filters, figures: dict) -> list[str]:
    """Names with a number that isn't a figure: products, pages and weeks."""
    names = []
    for week in filters.weeks + filters.compare_with:
        names += [*names_with_digits(week, figures["period"]), week[5:], f"week {int(week[6:])}"]
    for old in figures["old_weeks"]:
        for found in old["figures"].values():
            names += [row["page"].rstrip("/").split("/")[-1] for row in found["unsupported"]]
    return names


def keep_marks(refs: list[str]) -> list[str]:
    """Only the marks. The model sometimes also names "figures" or an assistant as its source."""
    return [mark for ref in refs for mark in MARK.findall(ref)]


async def write_step(state: State) -> State:
    """Write the answer. If no draft is right, the page shows the figures and the links."""
    chosen = state["chosen"]
    keys = {f"C{number}": record["conversation_key"] for number, record in enumerate(chosen, start=1)}
    allowed = numbers_in(without_keys(state["figures"]))
    names = allowed_names(state["filters"], state["figures"])

    def check(written: Written) -> list[str]:
        for paragraph in written.paragraphs:
            paragraph.refs = keep_marks(paragraph.refs)
        return problems(written, allowed, names, list(keys), [])  # quotes are only forbidden in reports

    written, _ = await write_checked(chat, chat_prompt(), make_material(state), check)
    if not written:
        return {"paragraphs": [{"text": CHECK_FAILED, "keys": list(keys.values())}]}
    paragraphs = []
    for paragraph in written.paragraphs:
        used_keys = list(dict.fromkeys(keys[ref] for ref in paragraph.refs))  # each one once
        paragraphs.append({"text": MARKS.sub("", paragraph.text).strip(), "keys": used_keys})
    if paragraphs and not any(paragraph["keys"] for paragraph in paragraphs):
        paragraphs[-1]["keys"] = list(keys.values())  # the figures count these conversations
    return {"paragraphs": paragraphs}


# --- the workflow ---


def route(state: State) -> str:
    """Stop as soon as there is an answer."""
    return "stop" if "paragraphs" in state else "go on"


def build_graph() -> CompiledStateGraph:
    """The steps and their order."""
    graph = StateGraph(State)
    graph.add_node("understand", understand_step)
    graph.add_node("find", find_step)
    graph.add_node("write", write_step)
    graph.add_edge(START, "understand")
    graph.add_conditional_edges("understand", route, {"stop": END, "go on": "find"})
    graph.add_conditional_edges("find", route, {"stop": END, "go on": "write"})
    graph.add_edge("write", END)
    return graph.compile()


GRAPH = build_graph()


async def answer(question: str, history: list[dict]) -> dict:
    """Answer a manager's question. Nothing is saved."""
    state = await GRAPH.ainvoke({"question": question, "history": history})
    return {
        "answer_id": uuid4().hex,
        "paragraphs": state["paragraphs"],
        "figures": state.get("figures"),
        "notes": state.get("notes", []),
        "conversations": [record["conversation_key"] for record in state["chosen"]],
    }
