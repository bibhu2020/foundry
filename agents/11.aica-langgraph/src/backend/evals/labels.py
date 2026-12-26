"""Label check: masks the labeled conversations and compares the result with what is known about them.

Step 3 adds the labels of the analysis. Nothing is stored in the database.

python -m evals.labels
"""

import asyncio
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass

from aica import masking, source
from aica.clients import close_all, cost_of
from aica.config import DATA_DIR, PARALLEL, RESULTS_DIR

NUMBERS_TARGET = 1.00  # emails, phone numbers, account and order numbers
NAMES_TARGET = 0.95  # names and addresses


@dataclass
class Case:
    """A labeled conversation and its masked form."""

    label: dict
    masked: masking.Masked


def read_lines(file) -> list[dict]:
    """The rows of a file with one JSON object per line."""
    return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]


async def mask_all(bots: tuple[str, ...]) -> list[Case]:
    """Mask the labeled conversations of these bots, PARALLEL at a time."""
    labels = [label for label in read_lines(DATA_DIR / "_eval" / "labels.jsonl") if label["bot"] in bots]
    raws = {raw["id"]: raw for bot in bots for raw in read_lines(DATA_DIR / "source" / f"{bot}.jsonl")}
    cases = []
    for first in range(0, len(labels), PARALLEL):
        batch = labels[first : first + PARALLEL]
        conversations = [source.to_conversation(label["bot"], raws[label["id"]]) for label in batch]
        results = await asyncio.gather(*[masking.mask(conversation) for conversation in conversations])
        for label, masked in zip(batch, results, strict=True):
            cases.append(Case(label, masked))
    return cases


def what_is_left(kind: str, value: str, text: str) -> list[str]:
    """The parts of a planted value that are still readable."""
    parts = [value]
    if kind == "name":
        parts += masking.name_words(value)
    if kind == "address":
        parts += [part.strip() for part in value.split(",")]
    return [part for part in parts if re.search(rf"(?<!\w){re.escape(part)}(?!\w)", text, flags=re.IGNORECASE)]


def check_masking(cases: list[Case]) -> tuple[bool, list[dict]]:
    """Compare with the planted values. Returns whether the targets are met, and the mistakes."""
    planted = Counter()
    found = Counter()
    mistakes = []
    for case in cases:
        text = "\n".join(message.text for message in case.masked.messages)
        for item in case.label["personal_data"]:
            group = "names and addresses" if item["kind"] in ("name", "address") else "numbers and emails"
            planted[group] += 1
            left = what_is_left(item["kind"], item["value"], text)
            if left:
                mistakes.append({"id": case.label["id"], "kind": item["kind"], "value": item["value"], "left": left})
            else:
                found[group] += 1

    all_met = True
    for group, target in (("numbers and emails", NUMBERS_TARGET), ("names and addresses", NAMES_TARGET)):
        share = found[group] / planted[group]
        met = share >= target
        all_met = all_met and met
        print(f"Masked {group}: {found[group]} of {planted[group]} ({share:.1%}), target {target:.0%}: {met}")
    return all_met, mistakes


def print_tags(cases: list[Case]) -> None:
    """How often each tag was used, to notice false alarms."""
    tags = Counter()
    for case in cases:
        for message in case.masked.messages:
            tags.update(re.findall(r"\[[A-Z_]+\]", message.text))
    print("Tags: " + ", ".join(f"{tag} {count}" for tag, count in tags.most_common()))


async def main() -> bool:
    """Mask, compare and save the mistakes. True if the targets are met."""
    try:
        cases = await mask_all(source.BOTS)
    finally:
        await close_all()
    met, mistakes = check_masking(cases)
    print_tags(cases)
    print(f"Cost: {sum(cost_of(case.masked.usage) for case in cases):.2f} US dollars")

    # Only made-up data, and .results/ isn't in Git
    texts = {case.label["id"]: [message.text for message in case.masked.messages] for case in cases}
    RESULTS_DIR.mkdir(exist_ok=True)
    file = RESULTS_DIR / "masking.json"
    file.write_text(json.dumps({"mistakes": mistakes, "masked": texts}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(mistakes)} mistakes, details in {file}")
    return met


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
