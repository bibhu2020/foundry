"""Runs the evaluation, and writes .results/report.md with every target and its result.

python -m evals.report                             everything, costs about 0.50 US dollars
python -m evals.report tests collecting scores     only these parts, these three are free

"speed" needs the simulated servers and the backend, so start them first.
"""

import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from appvitals import store
from appvitals.config import CODE_VERSION, RESULTS_DIR

# Each part is a program of its own, because some replace functions of AppVitals
PARTS = {
    "tests": ["pytest", "-q", "tests"],
    "collecting": ["evals.collecting"],
    "scores": ["evals.scores"],
    "safety": ["evals.safety"],
    "drafting": ["evals.drafting"],
    "reports": ["evals.reports"],
    "speed": ["evals.speed"],
}
# Parts of a group run at the same time. "reports" and "speed" measure time, so they run alone
GROUPS = (("tests", "collecting", "scores"), ("safety", "drafting"), ("reports",), ("speed",))
RESULT_WORDS = ("ok ", "MISSED ")
NOTE_START = " " * 8  # lines such as "        A month costs 0.30 US dollars."

BY_HAND = "Pages, review and feedback aren't checked by a program. The README lists what to try in the browser."


def run_part(part: str) -> list[str]:
    """Run one part, and return its lines about targets, and its notes."""
    print(f"{part} ...", flush=True)
    command = [sys.executable, "-m", *PARTS[part]]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    lines = result.stdout.rstrip().splitlines()
    if part == "tests":
        word = "ok" if result.returncode == 0 else "MISSED"
        return [f"{word:7} Tests: {lines[-1] if lines else 'no output'}"]

    found = [line for line in lines if line.startswith((*RESULT_WORDS, NOTE_START))]
    missed = any(line.startswith("MISSED ") for line in found)
    if result.returncode != 0 and not missed:  # it stopped before the end
        errors = result.stderr.rstrip().splitlines()
        reason = (errors or lines or ["no output"])[-1]
        found.append(f"MISSED  The part {part} stopped: {reason}")
    return found


def run_parts(wanted: list[str]) -> dict[str, list[str]]:
    """The lines of all wanted parts."""
    found = {}
    for group in GROUPS:
        parts = [part for part in group if part in wanted]
        with ThreadPoolExecutor() as pool:
            for part, lines in zip(parts, pool.map(run_part, parts), strict=True):
                found[part] = lines
    return found


def make_report(found: dict[str, list[str]]) -> str:
    """The report as Markdown, with one table for each part."""
    results = [line for lines in found.values() for line in lines if line.startswith(RESULT_WORDS)]
    met = sum(line.startswith("ok ") for line in results)
    text = [
        "# AppVitals: results of the evaluation",
        "",
        f"{store.now():%d %B %Y, %H:%M} UTC, version {CODE_VERSION}",
        "",
        f"**{met} of {len(results)} targets are met.** {BY_HAND}",
    ]
    left_out = [part for part in PARTS if part not in found]
    if left_out:
        text += ["", f"Not run: {', '.join(left_out)}"]

    for part, lines in found.items():
        text += ["", f"## {part}", "", "| | What | Result |", "|---|---|---|"]
        notes = []
        for line in lines:
            if line.startswith(NOTE_START):
                notes.append(line.strip())
            else:
                name, _, result = line[8:].partition(": ")
                text.append(f"| {line[:7].strip()} | {name} | {result} |")
        if notes:
            text += ["", *[f"- {note}" for note in notes]]
    return "\n".join(text) + "\n"


def main(wanted: list[str]) -> bool:
    """Run the parts, show the report and save it. True if every target is met."""
    found = run_parts(wanted)
    report = make_report(found)
    RESULTS_DIR.mkdir(exist_ok=True)
    file = RESULTS_DIR / "report.md"
    file.write_text(report, encoding="utf-8")
    print(f"\n{report}\nSaved in {file}")
    return not any(line.startswith("MISSED ") for lines in found.values() for line in lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m evals.report")
    parser.add_argument("parts", nargs="*", metavar="part", help=f"one of: {', '.join(PARTS)}. Default: all")
    chosen = parser.parse_args().parts or list(PARTS)
    unknown = [part for part in chosen if part not in PARTS]
    if unknown:
        parser.error(f"unknown part {', '.join(unknown)}")
    sys.exit(0 if main(chosen) else 1)
