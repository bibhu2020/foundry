"""Weekly reports: code computes the figures, a model writes the text, and code checks it."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from datetime import time as day_time

from aica import store
from aica.catalog import PRODUCTS
from aica.checks import MARKS, Written, numbers_in, problems, write_checked
from aica.clients import Usage, add_usage, cost_of, writer
from aica.config import REPORT_HOUR, REPORT_MAX_LINKS, REPORT_MAX_SUMMARIES
from aica.figures import compare, compute, previous, week_of, week_start
from aica.prompts import REPORT_FOCUS, report_prompt
from aica.source import BOTS

MAX_WEEKS = 12  # older ones would miss conversations that have expired
NOTHING_TO_REPORT = "Nothing to report this week."
FRUSTRATION_ORDER = ("high", "some", "none")


# --- when ---


def due_time(week: str) -> datetime:
    """When the report of a week may be written: Monday 01:00 UTC, so that late conversations are included."""
    return datetime.combine(week_start(week) + timedelta(weeks=1), day_time(REPORT_HOUR), UTC)


async def create_due_reports() -> None:
    """Write the missing reports, oldest first, because each one is compared with the one before."""
    now = store.now()
    oldest = previous(week_of(now), MAX_WEEKS)
    existing = {report["id"] for report in await store.list_reports()}
    for week in await store.list_weeks(BOTS):
        if week >= oldest and now >= due_time(week) and week not in existing:
            usage = await create_report(week)
            print(f"Report for {week} created. {cost_of(usage):.2f} US dollars")


# --- what the model gets ---


def choose_executive(records: list[dict]) -> list[dict]:
    """High frustration first, then unsolved ones, then the rest; evenly from all bots."""
    by_bot = []
    for bot in sorted({record["bot"] for record in records}):
        found = [record for record in records if record["bot"] == bot]
        by_bot.append(sorted(found, key=executive_order))
    chosen = []
    for position in range(max((len(found) for found in by_bot), default=0)):
        for found in by_bot:
            if position < len(found):
                chosen.append(found[position])
    return chosen[:REPORT_MAX_SUMMARIES]


def executive_order(record: dict) -> tuple:
    """For sorting. The key at the end makes the order the same each time."""
    labels = record["labels"]
    is_unsolved = labels["outcome"] == "not_solved"
    return FRUSTRATION_ORDER.index(labels["frustration"]), not is_unsolved, record["conversation_key"]


# Each report and how it chooses its conversations. Step 7 adds the other three
REPORTS = {"executive": choose_executive}


def without_keys(value):
    """The same figures without the conversation keys, which the model doesn't need."""
    if isinstance(value, dict):
        return {name: without_keys(item) for name, item in value.items() if name != "keys"}
    if isinstance(value, list):
        return [without_keys(item) for item in value]
    return value


def show_name(group: str) -> str:
    """ "ask-microsoft" -> "Ask Microsoft"."""
    return "All assistants" if group == "all" else group.replace("-", " ").title()


def wanted_most(by_intent: dict[str, int]) -> str:
    """The 3 most frequent intents, and those with the same count as the third."""
    if not by_intent:
        return "nothing"
    highest = sorted(by_intent.values(), reverse=True)[:3]
    found = [f"{intent.replace('_', ' ')} ({count})" for intent, count in by_intent.items() if count >= highest[-1]]
    return ", ".join(found)


def make_overview(figures: dict) -> list[str]:
    """The main figures in words, so that the model doesn't mix up what they count."""
    lines = []
    for group, found in figures.items():
        name = show_name(group)
        lines.append(
            f"Overview, {name}: {found['conversations']} conversations, {found['counted']} of them counted. "
            f"Of the counted ones, {found['solved_percent']}% were solved, "
            f"{found['without_person_percent']}% didn't need a person, "
            f"{found['high_frustration_percent']}% showed high frustration."
        )
        lines.append(f"Wanted most, {name}: {wanted_most(found['by_intent'])}")
    return lines


def with_names(figures: dict) -> str:
    """Figures or changes as the model reads them."""
    return json.dumps({show_name(group): without_keys(found) for group, found in figures.items()})


def make_material(week: str, figures: dict, changes: dict | None, chosen: list[dict]) -> str:
    """The figures, and one line for each chosen conversation."""
    lines = [f"Week: {week}", "", *make_overview(figures), "", "All figures:", with_names(figures), ""]
    if changes:
        lines += ["Change since the week before (percentages in points):", with_names(changes)]
    else:
        lines += ["There is no report for the week before, so nothing can be compared."]
    lines += ["", "Conversations:"]
    for number, record in enumerate(chosen, start=1):
        labels = record["labels"]
        lines.append(
            f"C{number} ({show_name(record['bot'])}, intent {labels['intent']}, outcome {labels['outcome']}, "
            f"frustration {labels['frustration']}): {labels['summary']}"
        )
    return "\n".join(lines)


def names_with_digits(week: str) -> list[str]:
    """Names that contain a number which isn't a figure."""
    names = [week, previous(week)]
    for product in PRODUCTS:
        for name in [product["name"], *product["aliases"]]:
            if any(character.isdigit() for character in name):
                names.append(name)
    return names


# --- writing ---


async def read_texts(records: list[dict]) -> list[str]:
    """All masked messages of these conversations, to find quotes."""
    transcripts = await asyncio.gather(*[store.read_transcript(record["conversation_key"]) for record in records])
    texts = []
    for transcript in transcripts:
        if transcript:
            texts += [message["text"] for message in transcript["messages"]]
    return texts


async def write_text(
    name: str, week: str, figures: dict, changes: dict | None, counted: list[dict]
) -> tuple[list[dict] | None, Usage]:
    """The paragraphs of one report. None if no draft passed the checks."""
    chosen = REPORTS[name](counted)
    if not chosen:
        return [{"text": NOTHING_TO_REPORT, "keys": []}], Usage()
    keys = {f"C{number}": record["conversation_key"] for number, record in enumerate(chosen, start=1)}
    allowed = numbers_in(without_keys(figures)) | numbers_in(changes)
    names = names_with_digits(week)
    texts = await read_texts(chosen)

    def check(written: Written) -> list[str]:
        return problems(written, allowed, names, list(keys), texts)

    material = make_material(week, figures, changes, chosen)
    written, usage = await write_checked(writer, report_prompt(REPORT_FOCUS[name]), material, check)
    if not written:
        return None, usage
    paragraphs = []
    for paragraph in written.paragraphs:
        used_keys = list(dict.fromkeys(keys[ref] for ref in paragraph.refs))[:REPORT_MAX_LINKS]  # each one once
        paragraphs.append({"text": MARKS.sub("", paragraph.text).strip(), "keys": used_keys})
    return paragraphs, usage


async def create_report(week: str) -> Usage:
    """Compute, write and save the report of a week. Replaces the one that exists."""
    records = await store.list_records([week], BOTS)
    counted = [record for record in records if record["status"] == "counted"]
    figures = compute(records)
    # From the saved report, because the conversations expire after 90 days
    before = await store.read_report(previous(week))
    changes = compare(figures, before["figures"]) if before else None

    texts = {}
    left_out_texts = []
    total = Usage()
    for name in REPORTS:
        paragraphs, usage = await write_text(name, week, figures, changes, counted)
        total = add_usage(total, usage)
        texts[name] = paragraphs or []
        if paragraphs is None:
            left_out_texts.append(name)

    report = {
        "id": week,
        "created_at": store.now().isoformat(),
        "figures": figures,
        "changes": changes,
        "texts": texts,
        "left_out_texts": left_out_texts,
        "keys": sorted(record["conversation_key"] for record in records),
    }
    await store.save_report(report)
    return total


# --- afterwards ---


async def report_state(report: dict) -> dict[str, bool]:
    """Whether the results of the week have changed since, and whether the report can be rebuilt."""
    known = set()
    for bot in BOTS:
        known |= set(await store.list_states(bot))
    can_rebuild = known.issuperset(report["keys"])  # removed ones still have a record
    if not can_rebuild:
        return {"changed": False, "can_rebuild": False}
    records = await store.list_records([report["id"]], BOTS)
    return {"changed": compute(records) != report["figures"], "can_rebuild": True}
