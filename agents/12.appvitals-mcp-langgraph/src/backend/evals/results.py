"""Prints and saves the results of an evaluation."""

import json

from appvitals.config import RESULTS_DIR


class Results:
    """The results of one part, such as "collecting"."""

    def __init__(self, part: str):
        self.part = part
        self.measures = []

    def add(self, name: str, total: int, mistakes: list) -> None:
        """One measure whose target is 100%. Without any case, it is missed."""
        ok = total > 0 and not mistakes
        right = total - len(mistakes)
        print(f"{'ok' if ok else 'MISSED':7} {name}: {right:,} of {total:,} (target 100%)", flush=True)
        self.measures.append({"name": name, "ok": ok, "right": right, "total": total, "mistakes": mistakes[:100]})

    def save(self) -> bool:
        """Write .results/{part}.json. Returns whether all targets were met."""
        RESULTS_DIR.mkdir(exist_ok=True)
        text = json.dumps(self.measures, indent=1, ensure_ascii=False) + "\n"
        (RESULTS_DIR / f"{self.part}.json").write_text(text, encoding="utf-8")
        return all(measure["ok"] for measure in self.measures)
