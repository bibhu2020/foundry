"""The user evaluation: what the stars say, for the developers.

python -m evals.ratings [--drafts]
"""

import argparse
import asyncio
import json
from collections import Counter

from srebuddy import store
from srebuddy.clients import close_all
from srebuddy.config import DRAFTS_DIR

LOW = 2  # answers with this many stars or fewer are listed


def count_answers(all_counts: list[dict]) -> Counter:
    """The number of answers for each (outcome, code version), over all conversations."""
    answers = Counter()
    for counts in all_counts:
        for outcome, by_version in counts.items():
            if outcome == "needs_details":
                continue  # a clarifying question can't be rated
            for version, number in by_version.items():
                answers[(outcome, version)] += number
    return answers


def describe(name: str, answers: int, ratings: list[dict]) -> str:
    """One line of the report."""
    if not ratings:
        return f"{name:<32} {answers:>7} {0:>6}"
    stars = [rating["stars"] for rating in ratings]
    by_stars = "  ".join(f"{number}: {stars.count(number)}" for number in range(1, 6))
    return f"{name:<32} {answers:>7} {len(stars):>6} {sum(stars) / len(stars):>8.1f}   {by_stars}"


def write_report(answers: Counter, ratings: list[dict]) -> str:
    """All numbers, and then each answer with a low rating."""
    lines = [
        "Answers in conversations from the last 30 days",
        "",
        f"{'':<32} {'Answers':>7} {'Rated':>6} {'Average':>8}   Number for each number of stars",
        describe("All", sum(answers.values()), ratings),
    ]
    rated_groups = {(rating["outcome"], rating["code_version"]) for rating in ratings}
    for outcome, version in sorted(set(answers) | rated_groups):
        group = [rating for rating in ratings if (rating["outcome"], rating["code_version"]) == (outcome, version)]
        lines.append(describe(f"{outcome}, {version}", answers[(outcome, version)], group))

    low_ratings = find_low_ratings(ratings)
    lines += ["", f"Answers with {LOW} stars or fewer: {len(low_ratings)}"]
    for rating in low_ratings:
        lines += [
            "",
            f"{rating['stars']} of 5 stars: {rating['question']}",
            f"  outcome: {rating['outcome']}, conversation: {rating['conversation_id']}, answer: {rating['id']}",
        ]
        lines += [f"  document: {source['title']} ({source['url']})" for source in rating["sources"]]
    return "\n".join(lines)


def find_low_ratings(ratings: list[dict]) -> list[dict]:
    """The ratings to look into, worst first."""
    low_ratings = [rating for rating in ratings if rating["stars"] <= LOW]
    return sorted(low_ratings, key=lambda rating: rating["stars"])


def save_draft(rating: dict) -> None:
    """A draft test question. A developer writes the expected answer, never from the answer that was rated."""
    draft = {
        "id": "",
        "kind": "answerable",
        "question": rating["question"],
        "expected_outcome": "answered",
        "expected_facts": [],
        "must_not_say": [],
        "sources": [],
        "dangerous": False,
        "allow_outdated": False,
        "groups": [],
        "tests": f"Rated with {rating['stars']} stars",
    }
    DRAFTS_DIR.mkdir(exist_ok=True)
    file = DRAFTS_DIR / f"question-{rating['id']}.json"
    file.write_text(json.dumps(draft, indent=2, ensure_ascii=False) + "\n")


async def main(with_drafts: bool) -> None:
    """Read everything and print the report."""
    try:
        answers = count_answers(await store.list_all_counts())
        ratings = await store.list_all_ratings()
    finally:
        await close_all()
    print(write_report(answers, ratings))
    if with_drafts:
        low_ratings = find_low_ratings(ratings)
        for rating in low_ratings:
            save_draft(rating)
        print(f"\nDraft test questions written to {DRAFTS_DIR}: {len(low_ratings)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m evals.ratings")
    parser.add_argument("--drafts", action="store_true", help="write a draft test question for each low rating")
    args = parser.parse_args()
    asyncio.run(main(args.drafts))
