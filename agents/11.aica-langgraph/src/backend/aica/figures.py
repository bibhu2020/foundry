"""Weeks and all counting. Reports and the chat get every number from here, never from a model."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta

LEFT_OUT = ("review", "held", "failed", "set_aside", "removed")

# --- weeks ---


def week_of(time: datetime) -> str:
    """The ISO week in UTC, such as 2026-W51."""
    year, week, _ = time.astimezone(UTC).isocalendar()
    return f"{year}-W{week:02d}"


def week_start(week: str) -> date:
    """The Monday of a week."""
    return date.fromisocalendar(int(week[:4]), int(week[6:]), 1)


def previous(week: str, n: int = 1) -> str:
    """The week that is n weeks earlier."""
    year, number, _ = (week_start(week) - timedelta(weeks=n)).isocalendar()
    return f"{year}-W{number:02d}"


def is_over(week: str, now: datetime) -> bool:
    """Whether the week has ended."""
    return week < week_of(now)


# --- counting ---


def percent(part: int, whole: int) -> int | None:
    """A whole number, with halves rounded up. None if there is nothing to count."""
    if whole == 0:
        return None
    return (200 * part + whole) // (2 * whole)


def by_count(counts: Counter) -> dict[str, int]:
    """Highest count first, then by name, so that the same data always gives the same report."""
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def sort_rows(rows: list[dict], *names: str) -> list[dict]:
    """The same order for lists. `names` are the fields that name a row."""
    return sorted(rows, key=lambda row: (-row["count"], *[row[name] for name in names]))


def count_feedback(counted: list[dict]) -> list[dict]:
    """How often there was the same kind of feedback about a product, and in which conversations."""
    counts = Counter()
    keys = defaultdict(set)
    for record in counted:
        for item in record["labels"]["feedback"]:
            kind = (item["product"], item["type"], item["severity"])
            counts[kind] += 1
            keys[kind].add(record["conversation_key"])
    rows = []
    for kind, count in counts.items():
        product, type_, severity = kind
        rows.append(
            {"product": product, "type": type_, "severity": severity, "count": count, "keys": sorted(keys[kind])}
        )
    return sort_rows(rows, "product", "type", "severity")


def count_refusals(counted: list[dict]) -> list[dict]:
    """How often a question was wrongly declined or redirected, and in which conversations. Always both rows."""
    rows = []
    for kind in ("wrongly_declined", "wrongly_redirected"):
        keys = sorted(record["conversation_key"] for record in counted if record["labels"][kind])
        rows.append({"kind": kind, "count": len(keys), "keys": keys})
    return rows


def count_buying(counted: list[dict]) -> dict:
    """In how many conversations there was each buying signal and each competitor."""
    conversations = 0
    signals = Counter()
    competitors = Counter()
    for record in counted:
        buying = record["labels"]["buying"]
        if buying:
            conversations += 1
            signals.update(set(buying["signals"]))
            competitors.update(set(buying["competitors"]))
    return {"conversations": conversations, "signals": by_count(signals), "competitors": by_count(competitors)}


def count_answers(counted: list[dict]) -> dict:
    """Claims that the cited pages don't support, and topics that are missing there."""
    checked = 0
    not_checked = 0
    claims = Counter()
    claim_keys = defaultdict(set)
    topics = defaultdict(list)
    topic_keys = defaultdict(set)
    for record in counted:
        answers = record["labels"]["answers"]
        if not answers:
            continue
        checked += answers["claims_checked"]
        not_checked += answers["not_checked"]
        for claim in answers["unsupported"]:
            claims[claim["page"]] += 1
            claim_keys[claim["page"]].add(record["conversation_key"])
        for missing in answers["missing_topics"]:
            topics[missing["product"]].append(missing["topic"])
            topic_keys[missing["product"]].add(record["conversation_key"])

    unsupported = []
    for page, count in claims.items():
        unsupported.append({"page": page, "count": count, "keys": sorted(claim_keys[page])})
    # Only the product is counted: the topics are free text, and two of them can mean the same
    missing_topics = []
    for product, found in topics.items():
        row = {"product": product, "count": len(found), "topics": sorted(found), "keys": sorted(topic_keys[product])}
        missing_topics.append(row)
    return {
        "claims_checked": checked,
        "not_checked": not_checked,
        "unsupported": sort_rows(unsupported, "page"),
        "missing_topics": sort_rows(missing_topics, "product"),
    }


def compute_group(records: list[dict]) -> dict:
    """The figures of these records. Everything except the first three uses only results that count."""
    counted = [record for record in records if record["status"] == "counted"]
    statuses = Counter(record["status"] for record in records)
    labels = [record["labels"] for record in counted]
    without_person = sum(label["outcome"] != "handed_to_person" for label in labels)
    solved = sum(label["outcome"] == "solved" for label in labels)
    high_frustration = sum(label["frustration"] == "high" for label in labels)
    return {
        "conversations": len(records) - statuses["empty"],
        "left_out": {status: statuses[status] for status in LEFT_OUT},
        "empty": statuses["empty"],
        "counted": len(counted),
        "by_intent": by_count(Counter(label["intent"] for label in labels)),
        "by_outcome": by_count(Counter(label["outcome"] for label in labels)),
        "by_mood": by_count(Counter(label["mood"] for label in labels)),
        "by_frustration": by_count(Counter(label["frustration"] for label in labels)),
        "without_person_percent": percent(without_person, len(counted)),
        "solved_percent": percent(solved, len(counted)),
        "high_frustration_percent": percent(high_frustration, len(counted)),
        "refusals": count_refusals(counted),
        "feedback": count_feedback(counted),
        "buying": count_buying(counted),
        **count_answers(counted),
    }


def compute(records: list[dict]) -> dict[str, dict]:
    """The figures of each bot, and of "all"."""
    figures = {"all": compute_group(records)}
    for bot in sorted({record["bot"] for record in records}):
        figures[bot] = compute_group([record for record in records if record["bot"] == bot])
    return figures


# --- comparing ---


def row_counts(rows: list[dict]) -> dict[str, int]:
    """A list as counts by name, such as "aks complaint high", so that it can be compared."""
    counts = {}
    for row in rows:
        names = [row[field] for field in ("kind", "product", "type", "severity", "page") if field in row]
        counts[" ".join(names)] = row["count"]
    return counts


def compare(now: dict, before: dict) -> dict:
    """The difference of every count, and of every percentage in points. What is missing on one side counts as 0."""
    changes = {}
    for name in [*now, *[name for name in before if name not in now]]:
        new = now.get(name)
        old = before.get(name)
        if isinstance(new, dict) or isinstance(old, dict):
            changes[name] = compare(new or {}, old or {})
        elif isinstance(new, list) or isinstance(old, list):
            changes[name] = compare(row_counts(new or []), row_counts(old or []))
        elif name.endswith("_percent"):
            changes[name] = None if new is None or old is None else new - old
        else:
            changes[name] = (new or 0) - (old or 0)
    return changes
