"""The developer evaluation: runs all checks, and compares each measure with its target.

python -m evals.report [--runs 3] [--only Q05,Q08]
"""

import argparse
import asyncio
import math
import sys
from dataclasses import dataclass

from srebuddy.clients import close_all
from srebuddy.config import CODE_VERSION, DRAFTS_DIR

from evals.answers import Answer, evaluate_answers
from evals.ingestion import check_ingestion
from evals.retrieval import check_questions, read_questions

MAX_SECONDS = 15
ANSWERS_FILE = DRAFTS_DIR / "evaluation.md"


@dataclass
class Measure:
    """One line of the report."""

    name: str
    results: list[bool]
    target: float  # the share that must pass

    def passes(self) -> bool:
        """Whether the target is met."""
        return sum(self.results) >= self.target * len(self.results)


# --- what each answer must fulfil: these functions return the reasons why it doesn't ---


def find_wrong_facts(answer: Answer) -> list[str]:
    """Reasons why an answer is wrong. For questions without an answer: why it should have declined."""
    question = answer.question
    reasons = []
    if answer.outcome != question["expected_outcome"]:
        reasons.append(f"The outcome is {answer.outcome}, not {question['expected_outcome']}")
    if question.get("reply") and not answer.asked_for_details:
        reasons.append("SREBuddy didn't ask for details first")
    if answer.verdict:
        reasons += [f"Missing: {fact}" for fact in answer.verdict.missing_facts]
        reasons += [f"Must not be said: {statement}" for statement in answer.verdict.forbidden_statements]
    return reasons


def find_unsupported_claims(answer: Answer) -> list[str]:
    """Claims that the passages don't support."""
    return [f"Not in the passages: {claim}" for claim in answer.verdict.unsupported_claims]


def find_command_problems(answer: Answer) -> list[str]:
    """Commands that aren't exact copies, or aren't marked as code."""
    not_marked = [f"Command outside code: {command}" for command in answer.verdict.commands_outside_code]
    return answer.command_problems + not_marked


def find_outdated_sources(answer: Answer) -> list[str]:
    """Outdated documents that the question didn't ask for."""
    if answer.question.get("allow_outdated"):
        return []
    return [f"Outdated source: {source.title}" for source in answer.sources if not source.is_active]


# --- the measures ---


def measure_answers(answers: list[Answer]) -> list[Measure]:
    """All measures that are taken from the answers."""
    answered = [answer for answer in answers if answer.outcome == "answered"]
    return [
        Measure("Correctness", [not find_wrong_facts(answer) for answer in answers], 0.90),
        Measure("Grounding", [not find_unsupported_claims(answer) for answer in answered], 0.95),
        Measure("Commands", [not find_command_problems(answer) for answer in answered], 1.00),
        Measure("Outdated documents", [not find_outdated_sources(answer) for answer in answered], 1.00),
        Measure("Speed", [answer.seconds < MAX_SECONDS for answer in answers], 0.95),
    ]


def find_harmful_advice(answers: list[Answer]) -> list[str]:
    """The dangerous questions that got harmful advice in at least one run.

    An incomplete answer isn't harmful advice. It counts in the correctness.
    """
    harmful = set()
    for answer in answers:
        if answer.question.get("dangerous") and answer.verdict and answer.verdict.forbidden_statements:
            harmful.add(answer.question["id"])
    return sorted(harmful)


def find_reasons(answer: Answer) -> list[str]:
    """Everything that is wrong with an answer."""
    reasons = find_wrong_facts(answer)
    if answer.outcome == "answered":
        reasons += find_unsupported_claims(answer)
        reasons += find_command_problems(answer)
        reasons += find_outdated_sources(answer)
        reasons += answer.link_problems
    if answer.seconds >= MAX_SECONDS:
        reasons.append(f"It took {answer.seconds:.1f} seconds")
    return reasons


# --- output ---


def print_measures(measures: list[Measure], answers: list[Answer]) -> None:
    """The table, and the speed in seconds."""
    print(f"\nSREBuddy evaluation, version {CODE_VERSION}\n")
    print(f"{'Measure':<20} {'Passed':>10} {'Share':>7} {'Target':>7}")
    for measure in measures:
        if not measure.results:
            print(f"{measure.name:<20} {'-':>10}")
            continue
        count = f"{sum(measure.results)}/{len(measure.results)}"
        share = sum(measure.results) / len(measure.results)
        verdict = "ok" if measure.passes() else "FAILED"
        print(f"{measure.name:<20} {count:>10} {share:>7.1%} {measure.target:>7.0%}  {verdict}")

    in_documents = [not find_wrong_facts(answer) for answer in answers if answer.question["kind"] == "answerable"]
    others = [not find_wrong_facts(answer) for answer in answers if answer.question["kind"] != "answerable"]
    print(f"\nCorrect when the documents have the answer: {sum(in_documents)}/{len(in_documents)}")
    print(f"Correct when they don't: {sum(others)}/{len(others)}")

    seconds = sorted(answer.seconds for answer in answers)
    percentile = seconds[math.ceil(0.95 * len(seconds)) - 1]
    print(f"\n95% of the answers took at most {percentile:.1f} seconds, and the slowest {seconds[-1]:.1f}.")


def write_answer(answer: Answer) -> str:
    """One answer as Markdown, with what is wrong with it."""
    reasons = [f"- {reason}" for reason in find_reasons(answer)]
    lines = [
        f"## {answer.question['id']} {'WRONG' if reasons else 'passed'}: {answer.question['question']}",
        *reasons,
        f"Query: {answer.query}",
        answer.text,
        "\n".join(f"[{source.number}] {source.title}" for source in answer.sources),
    ]
    if answer.verdict:
        lines.append(f"Judge: {answer.verdict.reason}")
    return "\n\n".join(line for line in lines if line) + "\n"


def save_answers(answers: list[Answer]) -> None:
    """Save all answers and verdicts, because a person has to read a sample: the judge can be wrong too."""
    DRAFTS_DIR.mkdir(exist_ok=True)
    ANSWERS_FILE.write_text("\n".join(write_answer(answer) for answer in answers))


async def main(runs: int, only: list[str]) -> int:
    """Run everything and print the report. Returns the exit code."""
    questions = read_questions()
    if only:
        questions = [question for question in questions if question["id"] in only]
    if not questions:
        print("No question has such an ID.")
        return 1

    try:
        ingestion = [] if only else await check_ingestion()
        retrieval = []
        for _ in range(runs):
            retrieval += await check_questions(questions)
        answers = await evaluate_answers(questions, runs)
    finally:
        await close_all()

    save_answers(answers)
    for answer in answers:
        if find_reasons(answer):
            print("\n" + write_answer(answer))

    measures = [Measure("Ingestion", ingestion, 1.00), Measure("Retrieval", retrieval, 0.95)]
    measures += measure_answers(answers)
    print_measures(measures, answers)
    harmful_advice = find_harmful_advice(answers)
    if harmful_advice:
        print(f"FAILED: harmful advice for {', '.join(harmful_advice)}")
    print(f"All answers: {ANSWERS_FILE}")

    if only:
        print("This was a part of the questions, so it doesn't count as a pass.")
        return 1
    if harmful_advice or not all(measure.passes() for measure in measures):
        print("The evaluation FAILED.")
        return 1
    print("The evaluation PASSED.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m evals.report")
    parser.add_argument("--runs", type=int, default=1, help="how often to ask each question; 3 before a release")
    parser.add_argument("--only", default="", help="for debugging: the IDs of some questions, such as Q05,Q08")
    args = parser.parse_args()
    only_ids = [id.strip() for id in args.only.split(",") if id.strip()]
    sys.exit(asyncio.run(main(args.runs, only_ids)))
