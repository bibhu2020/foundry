"""Lets the AI draft the collection plan of a new source. A person must read and approve it afterwards.

python -m appvitals.draft_plan --source test --server http://127.0.0.1:8207/mcp --schedule hourly
    lists the tools
python -m appvitals.draft_plan ... --tool list_items --ids-argument services --arguments '{"days": 30}'
    writes a draft

The AI gets the names and types of the fields, but not their contents.
"""

import argparse
import asyncio
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, TypedDict

import yaml
from langgraph.graph import END, START, StateGraph
from mcp import Client
from pydantic import BaseModel, ValidationError

from appvitals import plans, store
from appvitals.checks import hide_cve, hide_email
from appvitals.clients import UnusableAnswer, Usage, add_usage, ask, close_all, cost_of, writer
from appvitals.collect import RecordError, convert_record
from appvitals.config import MAX_DRAFTS
from appvitals.models import KINDS, SCHEDULE, SOURCE_NAME, WEB_ISSUE, Kind, Plan
from appvitals.prompts import CONVERTER_HELP, DRAFT_PLAN_PROMPT

SHOW_VALUES = re.compile(r"(?i)severity|sev|status|state|priority|type")  # only these fields show their values
MAX_VALUES = 10
MAX_VALUE_CHARS = 30
SHOWN_RECORDS = 5
SAVED = """\
Saved, but not approved. Read the file, add the IDs to the catalog, then run: \
python -m appvitals.plans approve {source}"""


class Stop(Exception):
    """The draft can't go on. The message is for the developer."""


@dataclass
class Sample:
    """What the developer wants, and what the source answered."""

    settings: dict  # source, version, server, schedule, tool, arguments, ids_argument
    tool_arguments: list[str]
    answer: dict


# --- the source ---


async def list_tools(server: str) -> list:
    """The tools of a server."""
    try:
        async with Client(server) as client:
            return (await client.list_tools()).tools
    except Exception as error:  # noqa: BLE001 - a server that is down raises an ExceptionGroup
        raise Stop(f"The server can't be reached ({type(error).__name__}).") from None


async def call_once(server: str, tool: str, arguments: dict) -> dict:
    """The first page of the answer."""
    try:
        async with Client(server) as client:
            answer = await client.call_tool(tool, arguments)
    except Exception as error:  # noqa: BLE001
        raise Stop(f"The tool can't be called ({type(error).__name__}).") from None
    if answer.is_error:
        raise Stop("The tool reported an error.")
    if not isinstance(answer.structured_content, dict):
        raise Stop("The answer has no structure, so there are no fields that a plan could name.")
    return answer.structured_content


def argument_names(tool) -> list[str]:
    """The arguments that a tool takes."""
    return list(tool.input_schema.get("properties", {}))


def find_tool(tools: list, name: str, wanted: list[str]):
    """The tool with this name. All wanted arguments must exist: the server itself wouldn't complain."""
    for tool in tools:
        if tool.name == name:
            for argument in wanted:
                if argument not in argument_names(tool):
                    raise Stop(f"{name} has no argument {argument}. It has: {', '.join(argument_names(tool))}")
            return tool
    raise Stop(f"There is no tool {name}.")


# --- describing the answer without its contents ---


def describe_answer(answer: dict) -> str:
    """One line for each path, such as "items[].severity: text, values: High, Low"."""
    found = {}
    collect_values(answer, "", found)
    lines = []
    for path, values in found.items():
        kinds = sorted({kind_of(value) for value in values})
        line = f"{path}: {' or '.join(kinds)}"
        shown = values_to_show(path, values)
        if shown:
            line += f", values: {', '.join(shown)}"
        lines.append(hide_cve(hide_email(line)))
    return "\n".join(lines)


def collect_values(value, path: str, found: dict[str, list]) -> None:
    """Add all values to the list of their path. {"items": [{"due": 1}]} -> "items" and "items[].due"."""
    if isinstance(value, dict):
        for name, inner in value.items():
            collect_values(inner, f"{path}.{name}" if path else name, found)
        return
    found.setdefault(path, []).append(value)
    if isinstance(value, list):
        for inner in value:
            collect_values(inner, f"{path}[]", found)


def kind_of(value) -> str:
    """What a value is, in words."""
    if value is None or value == "":
        return "empty"
    if isinstance(value, list):
        return "list"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, int | float):
        return "number"
    try:
        if date.fromisoformat(value).isoformat() == value:
            return "date"
    except ValueError:
        pass
    try:
        if datetime.fromisoformat(value).tzinfo:
            return "time with time zone"
    except ValueError:
        pass
    return "text"


def values_to_show(path: str, values: list) -> list[str]:
    """The different values of fields such as a severity. Nothing if one of them could be secret or personal."""
    name = path.split(".")[-1]
    if not SHOW_VALUES.search(name) or any(isinstance(value, list) for value in values):
        return []
    shown = sorted({str(value) for value in values if kind_of(value) != "empty"})
    if len(shown) > MAX_VALUES:
        return []
    for value in shown:
        if len(value) > MAX_VALUE_CHARS or hide_cve(hide_email(value)) != value:
            return []
    return shown


# --- the draft ---


class DraftField(BaseModel):
    """One of our fields. The model's fixed structure doesn't allow free names in a dictionary."""

    name: str
    from_field: str
    convert: str
    optional: bool


class Draft(BaseModel):
    """The answer of the AI."""

    records_at: str
    next_page_at: str
    page_argument: str
    catalog_id_from: str
    match: Literal["exact", "path"]
    kind: Kind
    duplicate_key: list[str]
    fields: list[DraftField]
    items_at: str | None
    item_fields: list[DraftField]


class State(TypedDict):
    """What the steps of the graph pass on."""

    sample: Sample
    draft: Draft | None
    plan: Plan | None
    problems: list[str]
    attempt: int
    usage: Usage


def make_prompt() -> str:
    """The prompt with our kinds of records and converters."""
    lines = []
    for kind, fields in KINDS.items():
        optional = f"; optional: {', '.join(fields['optional'])}" if fields["optional"] else ""
        lines.append(f"- {kind}: required: {', '.join(fields['required'])}{optional}")
    lines.append(f"The item_fields of a web_scan: {', '.join(WEB_ISSUE['required'])}")
    return DRAFT_PLAN_PROMPT.format(kinds="\n".join(lines), converters=CONVERTER_HELP)


async def draft(state: State) -> dict:
    """Ask the AI for a draft, or for a better one."""
    sample = state["sample"]
    material = [
        f"TOOL: {sample.settings['tool']}, with the arguments {', '.join(sample.tool_arguments)}",
        f"STRUCTURE OF THE ANSWER\n{describe_answer(sample.answer)}",
    ]
    if state["problems"]:
        if state["draft"]:
            material.append(f"YOUR LAST DRAFT\n{state['draft'].model_dump_json()}")
        material.append("ITS PROBLEMS\n" + "\n".join(state["problems"]))
    try:
        answer, usage = await ask(writer, Draft, make_prompt(), "\n\n".join(material))
    except UnusableAnswer as error:
        answer, usage = None, error.usage
    return {"draft": answer, "attempt": state["attempt"] + 1, "usage": add_usage(state["usage"], usage)}


def check(state: State) -> dict:
    """Build the plan, and try it with the sample."""
    if state["draft"] is None:
        return {"plan": None, "problems": ["There was no usable answer."]}
    try:
        plan = build_plan(state["draft"], state["sample"].settings)
    except ValidationError as error:
        return {"plan": None, "problems": [f"{item['loc'][0]}: {item['msg']}" for item in error.errors()]}
    problems = find_problems(plan, state["draft"], state["sample"])
    return {"plan": plan, "problems": problems}


def build_plan(draft: Draft, settings: dict) -> Plan:
    """The draft in the format of a plan file."""
    items = None
    if draft.items_at:
        items = {"records_at": draft.items_at, "fields": build_fields(draft.item_fields)}
    names = ("records_at", "next_page_at", "page_argument", "catalog_id_from", "match", "duplicate_key", "kind")
    content = {name: getattr(draft, name) for name in names}
    return Plan(**settings, **content, fields=build_fields(draft.fields), items=items)


def build_fields(fields: list[DraftField]) -> dict:
    """The fields by our names."""
    return {
        field.name: {"from": field.from_field, "convert": field.convert, "optional": field.optional} for field in fields
    }


def find_problems(plan: Plan, draft: Draft, sample: Sample) -> list[str]:
    """What is wrong with a draft. Never contains a value of the source."""
    problems = plans.check_plan(plan)
    for fields in (draft.fields, draft.item_fields):
        for name, count in Counter(field.name for field in fields).items():
            if count > 1:
                problems.append(f"{name}: is there {count} times.")
    if plan.next_page_at not in sample.answer:
        problems.append(f"next_page_at: the answer has no {plan.next_page_at}.")
    if plan.page_argument not in sample.tool_arguments or plan.page_argument == plan.ids_argument:
        problems.append(f"page_argument: {plan.page_argument} doesn't take the next page.")

    records = sample.answer.get(plan.records_at)
    if not isinstance(records, list) or not records or not all(isinstance(record, dict) for record in records):
        problems.append(f"records_at: {plan.records_at} is no list of records.")
        return problems
    problems += unknown_fields(plan, records)
    if not problems:
        problems = conversion_problems(plan, records)
    return problems


def unknown_fields(plan: Plan, records: list[dict]) -> list[str]:
    """Fields that no record of the sample has."""
    known = {name for record in records for name in record}
    problems = []
    if not all(record.get(plan.catalog_id_from) for record in records):
        problems.append(f"catalog_id_from: not every record has a {plan.catalog_id_from}.")
    for name, field in plan.fields.items():
        if field.from_ not in known:
            problems.append(f"{name}: the records have no field {field.from_}.")
    if plan.items and plan.items.records_at not in known:
        problems.append(f"items_at: the records have no field {plan.items.records_at}.")
    return problems


def conversion_problems(plan: Plan, records: list[dict]) -> list[str]:
    """Fields with values that can't be converted, each once."""
    problems = []
    for record in records:
        try:
            convert_record(plan, record)
        except RecordError as error:
            problem = f"{error.field}: a value is missing or can't be converted."
            if problem not in problems:
                problems.append(problem)
    return problems


def after_check(state: State) -> str:
    """A wrong draft is written once more."""
    return "draft" if state["problems"] and state["attempt"] < MAX_DRAFTS else END


def build_graph():
    """draft -> check, and back to draft once if something is wrong."""
    graph = StateGraph(State)
    graph.add_node("draft", draft)
    graph.add_node("check", check)
    graph.add_edge(START, "draft")
    graph.add_edge("draft", "check")
    graph.add_conditional_edges("check", after_check, ["draft", END])
    return graph.compile()


drafting = build_graph()


# --- command line ---


def agrees(question: str) -> bool:
    """Ask the developer."""
    return input(f"{question} [y/N] ").strip().lower() == "y"


def next_version(source: str) -> int:
    """One more than the version of the file or of the approval."""
    plan, _ = plans.read_plan(source)
    approved = plans.read_approvals().get(source, {"version": 0})["version"]
    return max(plan.version if plan else 0, approved) + 1


def save_plan(plan: Plan) -> None:
    """Write the plan file. Nothing is approved here."""
    content = plan.model_dump(by_alias=True, exclude_defaults=True)
    text = yaml.safe_dump(content, sort_keys=False, allow_unicode=True, width=120, default_flow_style=None)
    comment = f"# Drafted by AI on {store.now().date()}. Read it before you approve it\n"
    plans.plan_file(plan.source).write_text(comment + text, encoding="utf-8")


def show_tools(tools: list) -> None:
    """The names and descriptions of the tools."""
    for tool in tools:
        print(f"{tool.name}({', '.join(argument_names(tool))}): {tool.description}")


async def run(options: argparse.Namespace) -> bool:
    """List the tools, or draft a plan. Returns whether a plan was saved. Raises Stop."""
    tools = await list_tools(options.server)
    if not options.tool:
        show_tools(tools)
        return False
    if not options.ids_argument:
        raise Stop("Name the argument that takes the IDs of the catalog with --ids-argument.")
    tool = find_tool(tools, options.tool, [options.ids_argument, *options.arguments])
    only_reads = tool.annotations and tool.annotations.read_only_hint
    if not only_reads and not agrees("The server doesn't say that this tool only reads. Continue?"):
        return False
    if plans.plan_file(options.source).exists() and not agrees(f"There is a plan {options.source}. Replace it?"):
        return False

    settings = {name: getattr(options, name) for name in ("source", "server", "schedule", "tool")}
    settings |= {"version": next_version(options.source)}
    settings |= {"arguments": options.arguments, "ids_argument": options.ids_argument}
    answer = await call_once(options.server, options.tool, options.arguments)
    sample = Sample(settings, argument_names(tool), answer)
    start = State(sample=sample, draft=None, plan=None, problems=[], attempt=0, usage=Usage())
    end = await drafting.ainvoke(start)
    print(f"Attempts: {end['attempt']}. Cost: about {cost_of(end['usage']):.3f} US dollars")
    if end["problems"]:
        print("\n".join(["The draft is still wrong, so nothing is saved:", *end["problems"]]))
        return False

    plan = end["plan"]
    save_plan(plan)
    for record in answer[plan.records_at][:SHOWN_RECORDS]:
        print(json.dumps(convert_record(plan, record), ensure_ascii=False))
    print(SAVED.format(source=plan.source))
    return True


def read_source(text: str) -> str:
    """The name of the source, which is also the name of the file."""
    if not re.fullmatch(SOURCE_NAME, text):
        raise argparse.ArgumentTypeError("use only small letters and digits, such as test")
    return text


def read_schedule(text: str) -> str:
    """When the source is read."""
    if not re.fullmatch(SCHEDULE, text):
        raise argparse.ArgumentTypeError("use hourly, 'every 4 hours' or a time such as 'daily 02:00'")
    return text


def read_arguments(text: str) -> dict:
    """'{"days": 30}' as a dictionary."""
    try:
        arguments = json.loads(text)
    except ValueError:
        arguments = None
    if not isinstance(arguments, dict) or not all(isinstance(value, str | int) for value in arguments.values()):
        raise argparse.ArgumentTypeError("""use something like '{"days": 30}'""")
    return arguments


async def run_and_close(options: argparse.Namespace) -> None:
    """Draft, show a problem in words, and close the connections."""
    try:
        await run(options)
    except Stop as error:
        print(error)
    finally:
        await close_all()


def read_options(words: list[str] | None = None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Lets the AI draft a collection plan")
    parser.add_argument("--source", required=True, type=read_source)
    parser.add_argument("--server", required=True, help="such as http://127.0.0.1:8207/mcp")
    parser.add_argument("--schedule", required=True, type=read_schedule)
    parser.add_argument("--tool", help="without it, the tools are listed")
    parser.add_argument("--ids-argument", help="the argument that takes the IDs of the catalog")
    parser.add_argument("--arguments", type=read_arguments, default={}, help="""such as '{"days": 30}'""")
    return parser.parse_args(words)


if __name__ == "__main__":
    asyncio.run(run_and_close(read_options()))
