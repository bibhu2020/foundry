"""Reads, checks and approves collection plans.

python -m appvitals.plans                 lists all plans: approved, changed, not approved, wrong
python -m appvitals.plans approve icm     shows the plan, and asks before it approves it
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import yaml
from pydantic import ValidationError

from appvitals import store
from appvitals.config import DATA_DIR
from appvitals.convert import CONVERTERS
from appvitals.models import KINDS, WEB_ISSUE, Field, Plan

PLANS_DIR = DATA_DIR / "plans"

# Fields that can hold names or addresses of persons must not be collected
PERSON_FIELD = re.compile(r"(?i)e-?mail|assign|person|reporter|alias|contact|(?:created|changed|closed)_?by|user_?name")


# --- reading and checking ---


def plan_file(source: str) -> Path:
    """Where the plan of a source is."""
    return PLANS_DIR / f"{source}.yaml"


def read_plan(source: str) -> tuple[Plan | None, list[str]]:
    """A plan and its problems. Without a plan, the file can't be read."""
    try:
        content = yaml.safe_load(plan_file(source).read_text(encoding="utf-8"))
        plan = Plan.model_validate(content)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None, ["The file can't be read."]
    except ValidationError as error:
        return None, [f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in error.errors()]
    problems = check_plan(plan)
    if plan.source != source:
        problems.append(f"source must be {source}, like the name of the file.")
    return plan, problems


def load_plans() -> dict[str, Plan]:
    """All plans without problems. The files are read each time, so a change works without a restart."""
    plans = {}
    for path in sorted(PLANS_DIR.glob("*.yaml")):
        plan, problems = read_plan(path.stem)
        if plan and not problems:
            plans[plan.source] = plan
    return plans


def check_plan(plan: Plan) -> list[str]:
    """The problems of a plan in words. Empty if it is fine."""
    problems = check_fields(plan.fields, KINDS[plan.kind])
    for name in plan.duplicate_key:
        if name not in plan.fields:
            problems.append(f"duplicate_key: {name} is not a field of the plan.")
    if not plan.duplicate_key:
        problems.append("duplicate_key: at least one field is needed.")

    if plan.kind == "web_scan" and plan.items is None:
        problems.append("items: needed for web_scan.")
    if plan.kind != "web_scan" and plan.items is not None:
        problems.append("items: allowed only for web_scan.")
    if plan.items:
        problems += check_fields(plan.items.fields, WEB_ISSUE)
    if PERSON_FIELD.search(plan.catalog_id_from):
        problems.append(f"catalog_id_from: {plan.catalog_id_from} can hold a person.")
    return problems


def check_fields(fields: dict[str, Field], allowed: dict[str, list[str]]) -> list[str]:
    """The problems of the fields of a record, or of an item inside it."""
    problems = []
    for name in allowed["required"]:
        if name not in fields:
            problems.append(f"{name}: is missing.")
        elif fields[name].optional:
            problems.append(f"{name}: must not be optional.")
    for name, field in fields.items():
        if name not in allowed["required"] + allowed["optional"]:
            problems.append(f"{name}: unknown field.")
        if field.convert not in CONVERTERS:
            problems.append(f"{name}: unknown converter {field.convert}.")
        if PERSON_FIELD.search(field.from_):
            problems.append(f"{name}: {field.from_} can hold a person.")
    return problems


# --- approval ---


def fingerprint(path: Path) -> str:
    """SHA-256 of a file. Line endings are ignored, because Git can change them on Windows."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def read_approvals() -> dict[str, dict]:
    """The approved version of each source."""
    path = PLANS_DIR / "approvals.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def plan_status(source: str) -> str:
    """ "approved", "changed" since the approval, "not approved", or "wrong"."""
    plan, problems = read_plan(source)
    if plan is None or problems:
        return "wrong"
    approval = read_approvals().get(source)
    if approval is None:
        return "not approved"
    if approval["sha256"] != fingerprint(plan_file(source)):
        return "changed"
    return "approved"


def is_approved(source: str) -> bool:
    """Whether the plan may be used exactly as it is now."""
    return plan_status(source) == "approved"


def approve(source: str) -> None:
    """Show a plan, and approve it if the developer agrees. Only the command line calls this."""
    path = plan_file(source)
    plan, problems = read_plan(source)
    if plan is None or problems:
        print("\n".join([f"The plan {source} can't be approved:", *problems]))
        return
    shown = fingerprint(path)
    print(path.read_text(encoding="utf-8"))
    if input("Approve this version? [y/N] ").strip().lower() != "y":
        print("Not approved.")
        return
    if fingerprint(path) != shown:
        print("Not approved: the file has changed meanwhile.")
        return
    approvals = read_approvals()
    today = store.now().date().isoformat()
    approvals[source] = {"version": plan.version, "sha256": shown, "approved_on": today}
    text = json.dumps(approvals, indent=2, sort_keys=True) + "\n"
    (PLANS_DIR / "approvals.json").write_text(text, encoding="utf-8")
    print("Approved.")


def main() -> None:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Collection plans")
    parser.add_argument("command", nargs="?", choices=["list", "approve"], default="list")
    parser.add_argument("source", nargs="?")
    arguments = parser.parse_args()
    if arguments.command == "approve":
        if not arguments.source:
            parser.error("name a source, such as: approve icm")
        approve(arguments.source)
        return
    for path in sorted(PLANS_DIR.glob("*.yaml")):
        print(f"{path.stem:12} {plan_status(path.stem)}")
        for problem in read_plan(path.stem)[1]:
            print(f"             {problem}")


if __name__ == "__main__":
    main()
