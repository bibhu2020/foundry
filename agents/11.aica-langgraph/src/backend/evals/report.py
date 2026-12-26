"""The developer evaluation: runs all checks, and shows every target with its result.

python -m evals.report                      everything, costs about 2 US dollars
python -m evals.report tests collecting     only these parts, these two are free
"""

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from aica import store
from aica.config import CODE_VERSION, RESULTS_DIR

# Each part is a program of its own: some replace functions of AICA, and all close the Azure clients at the end
PARTS = {
    "tests": ["pytest", "-q", "tests"],
    "collecting": ["evals.collecting"],
    "labels": ["evals.labels"],
    "weekly": ["evals.weekly"],
    "chat": ["evals.chat"],
}
# Parts of a group run at the same time. "weekly" shares the model limit with "labels", and "chat" measures time
GROUPS = (("tests", "collecting", "labels"), ("weekly",), ("chat",))

NOT_HERE = """Not measured by a program:
- Pages and ratings: try them in the browser, with the mouse and with the keyboard.
- Store Assistant was added without changing the analysis: checked in build step 5."""


def find_measures(part: str, output: str, exit_code: int) -> list[str]:
    """The lines about targets. A part without any, or that has stopped with an error, gets a line of its own."""
    lines = output.strip().splitlines() or ["no output"]
    measures = []
    for line in lines:
        if line.startswith(("ok ", "MISSED", "NOT MEASURED")) and "target" in line:
            measures.append(line)
    if exit_code == 0 and not measures:
        return [f"ok     {part}: {lines[-1]}"]
    explained = any(not measure.startswith("ok ") for measure in measures)
    if exit_code != 0 and not explained:
        measures.append(f"FAILED {part}: {lines[-1]}")
    return measures


def run_part(part: str) -> list[str]:
    """Run one part, show what it prints, and return its measures."""
    command = [sys.executable, "-m", *PARTS[part]]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    print(f"--- {part} ---\n{result.stdout}", flush=True)
    return find_measures(part, result.stdout, result.returncode)


def read_mistakes(part: str) -> list | dict | None:
    """What a part has saved about its mistakes. None if it saves nothing."""
    file = RESULTS_DIR / f"{part}.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else None


def main(wanted: list[str]) -> bool:
    """Run the parts, print all measures together, and save them. True if every target is met."""
    measures = {}
    for group in GROUPS:
        parts = [part for part in group if part in wanted]
        with ThreadPoolExecutor() as pool:
            measures |= dict(zip(parts, pool.map(run_part, parts), strict=True))

    print(f"=== All targets, version {CODE_VERSION} ===")
    lines = [line for part in measures.values() for line in part]
    print("\n".join(lines))
    left_out = [part for part in PARTS if part not in wanted]
    if left_out:
        print(f"Not run: {', '.join(left_out)}")
    print(NOT_HERE)

    # Only made-up data, and .results/ isn't in Git
    RESULTS_DIR.mkdir(exist_ok=True)
    file = RESULTS_DIR / f"{store.now():%Y-%m-%d-%H%M%S}.json"
    details = {part: {"measures": found, "details": read_mistakes(part)} for part, found in measures.items()}
    content = {"version": CODE_VERSION, "parts": details}
    file.write_text(json.dumps(content, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Details in {file}")
    return all(line.startswith("ok ") for line in lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m evals.report")
    parser.add_argument("parts", nargs="*", metavar="part", help=f"one of: {', '.join(PARTS)}. Default: all")
    chosen = parser.parse_args().parts or list(PARTS)
    unknown = [part for part in chosen if part not in PARTS]
    if unknown:
        parser.error(f"unknown part {', '.join(unknown)}")
    sys.exit(0 if main(chosen) else 1)
