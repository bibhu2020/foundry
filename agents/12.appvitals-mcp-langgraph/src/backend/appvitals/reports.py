"""Writes the drafts of the weekly and monthly reports, and changes them during the review.

python -m appvitals.reports recreate 2026-W51 weekly_commerce
"""

import argparse
import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from appvitals import store
from appvitals.catalog import get_apps
from appvitals.checks import clean_comment, hide_cve, text_problems
from appvitals.clients import UnusableAnswer, Usage, add_usage, ask, close_all, cost_of, is_refused, writer
from appvitals.config import MAX_DRAFTS, REPORT_ATTEMPTS, REPORT_RETRY_MINUTES
from appvitals.facts import (
    Block,
    Period,
    after,
    before,
    collect_facts,
    make_blocks,
    make_phrases,
    period_of,
    read_period,
    write_material,
)
from appvitals.prompts import MONTHLY_PROMPT, WEEKLY_PROMPT

log = logging.getLogger("appvitals")

NO_DATA_DAYS = 7  # until a report without any data is tried again
TITLES = {
    "summary": "Summary",
    "themes": "Themes of repeat incidents",
    "risks": "Main risks",
    "actions": "Recommended actions",
}


class ReportChanged(Exception):
    """Someone else has changed the report."""


class WrongStatus(Exception):
    """This isn't possible with a report in this status."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


class WrongText(Exception):
    """A text of a reviewer that must not be saved."""

    def __init__(self, title: str, problems: list[str]):
        super().__init__(title)
        self.title = title
        self.problems = problems


# --- writing the texts ---


class Text(BaseModel):
    """One text of the AI."""

    key: str
    text: str


class Texts(BaseModel):
    """The answer of the AI."""

    texts: list[Text]


class State(TypedDict):
    """What the steps of the graph pass on."""

    period: Period
    blocks: dict[str, Block]
    phrases: list[str]
    with_titles: bool
    drafts: dict[str, str | None]
    wrong: dict[str, list[str]]  # the problems of the last drafts
    attempt: int
    refused: int
    was_refused: bool  # the last request
    usage: Usage


async def write(state: State) -> dict:
    """Ask the AI for all texts, or only for those that were wrong."""
    keys = state["wrong"] or state["blocks"]
    blocks = {key: state["blocks"][key] for key in keys}
    notes = {}
    for key, problems in state["wrong"].items():
        draft = hide_cve(state["drafts"].get(key, ""))
        notes[key] = f"YOUR LAST DRAFT: {draft}\nITS PROBLEMS: {' '.join(problems)}"
    material = write_material(state["period"], blocks, state["with_titles"], notes)
    prompt = WEEKLY_PROMPT if state["period"].kind == "weekly" else MONTHLY_PROMPT
    try:
        answer, usage = await ask(writer, Texts, prompt, material)
    except UnusableAnswer as error:
        return {"attempt": state["attempt"] + 1, "was_refused": False, "usage": add_usage(state["usage"], error.usage)}
    except Exception as error:
        if not is_refused(error):
            raise
        return {"refused": state["refused"] + 1, "was_refused": True, "with_titles": False}
    new_drafts = {text.key: text.text for text in answer.texts if text.key in blocks}
    return {
        "drafts": {**state["drafts"], **new_drafts},
        "attempt": state["attempt"] + 1,
        "was_refused": False,
        "usage": add_usage(state["usage"], usage),
    }


def check(state: State) -> dict:
    """Find the texts with problems."""
    wrong = {}
    for key, block in state["blocks"].items():
        problems = text_problems(state["drafts"].get(key, ""), block.facts, state["phrases"])
        if problems:
            wrong[key] = problems
    return {"wrong": wrong}


def leave_out(state: State) -> dict:
    """No text is better than a wrong one."""
    drafts = {}
    for key in state["blocks"]:
        drafts[key] = None if key in state["wrong"] else state["drafts"].get(key)
    return {"drafts": drafts}


def after_write(state: State) -> str:
    """After a refusal: once more without titles, then without the texts."""
    if not state["was_refused"]:
        return "check"
    return "write" if state["refused"] == 1 else "leave_out"


def after_check(state: State) -> str:
    """Wrong texts are written once more."""
    if not state["wrong"]:
        return END
    return "write" if state["attempt"] < MAX_DRAFTS else "leave_out"


def build_graph():
    """write -> check, and back to write once if something is wrong."""
    graph = StateGraph(State)
    graph.add_node("write", write)
    graph.add_node("check", check)
    graph.add_node("leave_out", leave_out)
    graph.add_edge(START, "write")
    graph.add_conditional_edges("write", after_write, ["check", "write", "leave_out"])
    graph.add_conditional_edges("check", after_check, ["write", "leave_out", END])
    graph.add_edge("leave_out", END)
    return graph.compile()


writing = build_graph()


async def write_texts(period: Period, facts: dict) -> tuple[dict[str, str | None], Usage]:
    """The checked texts by key. None for a text that was left out."""
    start = State(
        period=period,
        blocks=make_blocks(period, facts),
        phrases=make_phrases(period, facts),
        with_titles=True,
        drafts={},
        wrong={},
        attempt=0,
        refused=0,
        was_refused=False,
        usage=Usage(),
    )
    end = await writing.ainvoke(start)
    return end["drafts"], end["usage"]


# --- creating reports ---


def name_of(kind: str, organization: str | None) -> str:
    """ "weekly_data-platform" or "monthly_all"."""
    slug = re.sub(r"[^a-z0-9]+", "-", organization.lower()).strip("-") if organization else "all"
    return f"{kind}_{slug}"


def report_names(kind: str) -> dict[str, str | None]:
    """The reports of each period: the name of the report, and its organization."""
    if kind == "monthly":
        return {name_of(kind, None): None}
    organizations = sorted({app.organization for app in get_apps().values()})
    return {name_of(kind, organization): organization for organization in organizations}


def due_periods(kind: str, existing: list[str], now: datetime) -> list[Period]:
    """From the latest period with a report up to the last one that is due. Without any report: only the last."""
    last = period_of(kind, now.date())
    while last.due > now:
        last = before(last)
    if not existing:
        return [last]
    periods = []
    period = read_period(max(existing))  # again, because the program can have stopped between two organizations
    while period.last_day <= last.last_day:
        periods.append(period)
        period = after(period)
    return periods


async def write_due_reports(now: datetime) -> None:
    """Write all drafts that are missing."""
    reports = await store.list_reports()
    known = {(report["period"], report["id"].rsplit("_v", 1)[0]) for report in reports}
    for kind in ("weekly", "monthly"):
        existing = [report["period"] for report in reports if report["kind"] == kind]
        for period in due_periods(kind, existing, now):
            for name, organization in report_names(kind).items():
                if (period.id, name) in known:
                    continue
                attempt = await store.read_attempt(period.id, name)
                if attempt["next_try_at"] and datetime.fromisoformat(attempt["next_try_at"]) > now:
                    continue
                await create_report(period, organization, now)


async def create_report(period: Period, organization: str | None, now: datetime, version: int = 1) -> dict | None:
    """Collect the facts, let the AI write the texts, and save the draft. None if there is no report yet."""
    started = time.monotonic()
    name = name_of(period.kind, organization)
    run_id = f"report_{period.id}_{name}_{store.now():%Y%m%dT%H%M%S}"
    facts = await collect_facts(period, organization)
    if facts is None:
        await store.save_attempt(period.id, name, 0, now + timedelta(days=NO_DATA_DAYS))
        await store.save_run(run_id, "report", now, {"outcome": "no data"})
        return None

    usage = Usage()
    try:
        texts, usage = await write_texts(period, facts)
    except Exception as error:  # noqa: BLE001 - whatever the model does, the figures must get out
        log.warning("%s for %s: %s", name, period.id, type(error).__name__)
        attempts = (await store.read_attempt(period.id, name))["attempts"] + 1
        if attempts < REPORT_ATTEMPTS:
            await store.save_attempt(period.id, name, attempts, now + timedelta(minutes=REPORT_RETRY_MINUTES))
            return None
        texts = dict.fromkeys(make_blocks(period, facts))

    report = {
        "id": f"{name}_v{version}",
        "period": period.id,
        "kind": period.kind,
        "organization": organization,
        "version": version,
        "status": "draft",
        "created_at": store.now().isoformat(),
        "end": period.end.isoformat(),
        "facts": facts,
        "texts": [{"key": key, "title": title_of(key, facts), "text": text} for key, text in texts.items()],
        "approved_at": None,
        "withdrawn_at": None,
        "withdrawn_reason": None,
    }
    store.require_lock()
    await store.create_report(report)  # if it exists already, the older one stays
    details = {
        "outcome": "written",
        "seconds": round(time.monotonic() - started, 1),
        "tokens": {"input": usage.input_tokens, "output": usage.output_tokens},
        "cost": round(cost_of(usage), 4),
        "counts": {"texts": len(texts), "left_out": list(texts.values()).count(None)},
    }
    await store.save_run(run_id, "report", now, details)
    log.info("%s for %s written", name, period.id)
    return report


def title_of(key: str, facts: dict) -> str:
    """The heading of a text."""
    if not key.startswith("cause:"):
        return TITLES[key]
    app_id = key.removeprefix("cause:")
    return next(app["name"] for app in facts["apps"] if app["id"] == app_id)


# --- review ---


async def save_changes(report: dict, etag: str, changes: dict) -> None:
    """Save, unless someone else has changed the report since the browser has read it."""
    if not await store.replace_report({**report, **changes}, etag):
        raise ReportChanged


def require_status(report: dict, status: str) -> None:
    """Stop if the report has another status."""
    if report["status"] != status:
        raise WrongStatus(report["status"])


async def save_texts(report: dict, etag: str, texts: dict[str, str]) -> None:
    """Save the texts of a reviewer. The same checks as for the AI run again. An empty text is left out."""
    require_status(report, "draft")
    period = read_period(report["period"])
    blocks = make_blocks(period, report["facts"])
    phrases = make_phrases(period, report["facts"])
    changed = []
    for old in report["texts"]:
        text = texts.get(old["key"], old["text"] or "").strip()
        if text:
            problems = text_problems(text, blocks[old["key"]].facts, phrases)
            if problems:
                raise WrongText(old["title"], problems)
        changed.append({**old, "text": text or None})
    await save_changes(report, etag, {"texts": changed})


async def approve(report: dict, etag: str) -> None:
    """From now on, everyone sees it among the approved reports, and it doesn't change any more."""
    require_status(report, "draft")
    await save_changes(report, etag, {"status": "approved", "approved_at": store.now().isoformat()})


async def withdraw(report: dict, etag: str, reason: str) -> None:
    """Take an approved report back."""
    require_status(report, "approved")
    changes = {"status": "withdrawn", "withdrawn_at": store.now().isoformat()}
    await save_changes(report, etag, {**changes, "withdrawn_reason": clean_comment(reason)})


async def correct(report: dict) -> dict:
    """A new draft with the same figures and texts, as the next version."""
    require_status(report, "withdrawn")
    versions = await versions_of(report["period"], report["id"].rsplit("_v", 1)[0])
    if versions[-1]["id"] != report["id"]:
        raise ReportChanged
    version = report["version"] + 1
    new = {name: value for name, value in report.items() if not name.startswith("_")}  # without the etag
    new |= {"id": f"{report['id'].rsplit('_v', 1)[0]}_v{version}", "version": version, "status": "draft"}
    new |= {"created_at": store.now().isoformat(), "approved_at": None, "withdrawn_at": None, "withdrawn_reason": None}
    if not await store.create_report(new):
        raise ReportChanged
    return new


async def versions_of(period: str, name: str) -> list[dict]:
    """All versions of one report, oldest first."""
    found = await store.run_query(store.reports, store.ALL_ITEMS, {}, partition_key=period)
    own = [report for report in found if report["id"].rsplit("_v", 1)[0] == name]
    return sorted(own, key=lambda report: report["version"])


# --- command line ---


async def recreate(period_id: str, name: str) -> str:
    """Write a report again with new figures, for example after a mistake in a rule."""
    kind = name.split("_")[0]
    if kind not in ("weekly", "monthly") or name not in report_names(kind):
        return "There is no such report."
    period = read_period(period_id)
    if period.kind != kind:
        return "The period doesn't fit the report."
    if not await store.take_lock():
        return "Another AppVitals is collecting. Stop it and wait 5 minutes."
    versions = await versions_of(period_id, name)
    if any(report["status"] == "approved" for report in versions):
        return "Withdraw the approved version first."
    version = versions[-1]["version"] + 1 if versions else 1
    if await create_report(period, report_names(kind)[name], store.now(), version) is None:
        return "It couldn't be written. There is no data for this period, or the model is down."
    for report in versions:
        if report["status"] == "draft":
            await save_changes(report, report["_etag"], {"status": "replaced"})
    return f"Written as version {version}."


async def run(period_id: str, name: str) -> str:
    """Recreate a report, and close the connections."""
    try:
        return await recreate(period_id, name)
    finally:
        await store.release_lock()
        await close_all()


def main() -> None:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Reports")
    parser.add_argument("command", choices=["recreate"])
    parser.add_argument("period", help="such as 2026-W51 or 2026-12")
    parser.add_argument("report", help="such as weekly_commerce or monthly_all")
    arguments = parser.parse_args()
    print(asyncio.run(run(arguments.period, arguments.report)))


if __name__ == "__main__":
    main()
