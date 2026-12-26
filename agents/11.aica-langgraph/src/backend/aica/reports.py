"""Weekly reports: code computes the figures, a model writes the text, and code checks it."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from datetime import time as day_time

from aica import store
from aica.catalog import PRODUCT_NAMES, PRODUCTS
from aica.checks import MARKS, NUMBER, Written, numbers_in, problems, write_checked
from aica.clients import Usage, add_usage, cost_of, writer
from aica.config import REPORT_HOUR, REPORT_MAX_LINKS, REPORT_MAX_SUMMARIES
from aica.figures import compare, compute, previous, week_of, week_start
from aica.prompts import REPORT_FOCUS, report_prompt
from aica.source import BOTS

MAX_WEEKS = 12  # older ones would miss conversations that have expired
NOTHING_TO_REPORT = "Nothing to report this week."
FRUSTRATION_ORDER = ("high", "some", "none")
SEVERITY_ORDER = ("high", "medium", "low")
PRODUCT_FAMILIES = ("Microsoft 365", "M365")  # people also say them without "Personal" or "Family"

CHANGE_HEADING = (
    'Change since the week before. Counts are more or fewer, such as "3 fewer". Only percentages are in points:'
)

# The figures that a text is about. The executive summary gets all of them
OWN_FIGURES = {
    "product_feedback": ("counted", "feedback"),
    "content_gaps": ("counted", "missing_topics", "unsupported", "claims_checked", "not_checked"),
    "ai_risks": ("counted", "refusals", "unsupported", "claims_checked", "not_checked"),
}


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


def choose_feedback(records: list[dict]) -> list[dict]:
    """Conversations with feedback, highest severity first."""
    found = [record for record in records if record["labels"]["feedback"]]
    return sorted(found, key=feedback_order)[:REPORT_MAX_SUMMARIES]


def feedback_order(record: dict) -> tuple:
    """For sorting, by the most severe feedback of a conversation."""
    severities = [SEVERITY_ORDER.index(item["severity"]) for item in record["labels"]["feedback"]]
    return min(severities), record["conversation_key"]


def choose_gaps(records: list[dict]) -> list[dict]:
    """Conversations with missing topics or unsupported claims."""
    found = []
    for record in records:
        answers = record["labels"]["answers"]
        if answers and (answers["missing_topics"] or answers["unsupported"]):
            found.append(record)
    return sorted(found, key=by_key)[:REPORT_MAX_SUMMARIES]


def choose_risks(records: list[dict]) -> list[dict]:
    """Conversations with unsupported claims, or that were wrongly declined or redirected."""
    found = []
    for record in records:
        labels = record["labels"]
        has_claims = bool(labels["answers"] and labels["answers"]["unsupported"])
        if has_claims or labels["wrongly_declined"] or labels["wrongly_redirected"]:
            found.append(record)
    return sorted(found, key=by_key)[:REPORT_MAX_SUMMARIES]


def by_key(record: dict) -> str:
    """For sorting, so that the order is the same each time."""
    return record["conversation_key"]


# Each report and how it chooses its conversations
REPORTS = {
    "executive": choose_executive,
    "product_feedback": choose_feedback,
    "content_gaps": choose_gaps,
    "ai_risks": choose_risks,
}


def describe_findings(name: str, labels: dict) -> list[str]:
    """What this report is about in one conversation. The summary doesn't always say it."""
    answers = labels["answers"] or {"missing_topics": [], "unsupported": []}
    found = []
    if name == "product_feedback":
        for item in labels["feedback"]:
            product = PRODUCT_NAMES[item["product"]]
            found.append(f"{item['type']} about {product}, severity {item['severity']}: {item['text']}")
    if name == "content_gaps":
        for missing in answers["missing_topics"]:
            found.append(f"missing topic about {PRODUCT_NAMES[missing['product']]}: {missing['topic']}")
    if name in ("content_gaps", "ai_risks"):
        for claim in answers["unsupported"]:
            found.append(f"claim not found on {claim['page']}: {claim['claim']}")
    if name == "ai_risks":
        if labels["wrongly_declined"]:
            found.append("wrongly declined")
        if labels["wrongly_redirected"]:
            found.append("wrongly redirected")
    return found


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


def count_all(rows: list[dict], **values: str) -> int:
    """The sum of the counts of all rows with these values, such as type="complaint"."""
    total = 0
    for row in rows:
        if all(row[field] == value for field, value in values.items()):
            total += row["count"]
    return total


def make_totals(name: str, figures: dict) -> list[str]:
    """The totals of one of the other three reports in words, so that the model doesn't count itself."""
    lines = []
    for group, found in figures.items():
        line = f"Overview, {show_name(group)}: {found['counted']} counted conversations."
        if name == "product_feedback":
            complaints = count_all(found["feedback"], type="complaint")
            suggestions = count_all(found["feedback"], type="suggestion")
            line += f" Complaints: {complaints}, suggestions: {suggestions}."
        if name == "content_gaps":
            line += f" Missing topics: {count_all(found['missing_topics'])}."
        if name == "ai_risks":
            declined = count_all(found["refusals"], kind="wrongly_declined")
            redirected = count_all(found["refusals"], kind="wrongly_redirected")
            line += f" Wrongly declined: {declined}, wrongly redirected: {redirected}."
        if name in ("content_gaps", "ai_risks"):
            line += (
                f" Claims checked: {found['claims_checked']} (single claims, not conversations). "
                "Not found on the page that they cite: "
                f"{count_all(found['unsupported'])} claims, which cite {len(found['unsupported'])} different pages."
            )
        lines.append(line)
    return lines


def show_direction(points: int | None) -> str:
    """ "up 4 points", "down 1 point" or "unchanged"."""
    if points is None:
        return "can't be compared"
    if points == 0:
        return "unchanged"
    direction = "up" if points > 0 else "down"
    unit = "point" if abs(points) == 1 else "points"
    return f"{direction} {abs(points)} {unit}"


def describe_changes(changes: dict) -> list[str]:
    """The change of the main percentages in words, because the number check can't notice a wrong direction."""
    lines = []
    for group, found in changes.items():
        lines.append(
            f"Change, {show_name(group)}: solved {show_direction(found['solved_percent'])}, "
            f"didn't need a person {show_direction(found['without_person_percent'])}, "
            f"high frustration {show_direction(found['high_frustration_percent'])}."
        )
    return lines


def own_figures(name: str, figures: dict | None) -> dict | None:
    """Only the figures or changes that this report is about, so that it doesn't repeat the executive summary."""
    if figures is None or name not in OWN_FIGURES:
        return figures
    chosen = {}
    for group, found in figures.items():
        chosen[group] = {field: found[field] for field in OWN_FIGURES[name]}
    return chosen


def with_names(figures: dict) -> str:
    """Figures or changes as the model reads them."""
    return json.dumps({show_name(group): without_keys(found) for group, found in figures.items()})


def make_lines(name: str, figures: dict) -> list[str]:
    """The ready-made lines at the start of the material."""
    if name == "executive":
        return make_overview(figures)
    return make_totals(name, figures)


def make_material(name: str, week: str, figures: dict, changes: dict | None, chosen: list[dict]) -> str:
    """The figures of this report, and one line for each chosen conversation."""
    figures = own_figures(name, figures)
    changes = own_figures(name, changes)
    lines = [f"Week: {week}", "", *make_lines(name, figures), "", "All figures:", with_names(figures), ""]
    if changes:
        lines.append(CHANGE_HEADING)
        if name == "executive":
            lines += describe_changes(changes)
        lines.append(with_names(changes))
    else:
        lines += ["There is no report for the week before, so nothing can be compared."]
    lines += ["", "Conversations:"]
    for number, record in enumerate(chosen, start=1):
        labels = record["labels"]
        line = (
            f"C{number} ({show_name(record['bot'])}, intent {labels['intent']}, outcome {labels['outcome']}, "
            f"frustration {labels['frustration']}): {labels['summary']}"
        )
        findings = describe_findings(name, labels)
        if findings:
            line += f" Found: {'; '.join(findings)}"
        lines.append(line)
    return "\n".join(lines)


def names_with_digits(week: str, figures: dict) -> list[str]:
    """Names that contain a number which isn't a figure."""
    names = [week, previous(week), *PRODUCT_FAMILIES]
    for row in figures["all"]["unsupported"]:
        names.append(row["page"].rstrip("/").split("/")[-1])  # such as "m365-family"
    for product in PRODUCTS:
        for name in [product["id"], product["name"], *product["aliases"]]:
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
    allowed = numbers_in(without_keys(own_figures(name, figures))) | numbers_in(own_figures(name, changes))
    allowed |= set(NUMBER.findall("\n".join(make_lines(name, figures))))
    names = names_with_digits(week, figures)
    texts = await read_texts(chosen)

    def check(written: Written) -> list[str]:
        return problems(written, allowed, names, list(keys), texts)

    material = make_material(name, week, figures, changes, chosen)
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
    results = await asyncio.gather(*[write_text(name, week, figures, changes, counted) for name in REPORTS])
    for name, (paragraphs, usage) in zip(REPORTS, results, strict=True):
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
