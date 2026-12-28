"""Drafting a plan with a scripted AI and the test source. The plans are changed in a copy."""

import asyncio
import json
import shutil
from datetime import UTC, datetime

import pytest
from appvitals import draft_plan, plans
from appvitals.clients import UnusableAnswer, Usage
from appvitals.convert import CONVERTERS
from appvitals.draft_plan import Draft, DraftField, Stop, describe_answer
from appvitals.prompts import CONVERTER_HELP
from mcp import Client
from mcp.server import MCPServer
from simulated import servers

WORDS = ["--source", "test", "--server", "x", "--schedule", "hourly"]
TOOL = [*WORDS, "--tool", "list_items", "--ids-argument", "services", "--arguments", '{"days": 30}']


def make_draft(**changes) -> Draft:
    """A right draft for the test source, with some changes."""
    fields = {
        "id": ("item_key", "text", False),
        "title": ("summary", "text", False),
        "status": ("status", "text", True),
        "due_at": ("due", "end_of_day", True),
        "minutes": ("downtime_hours", "hours_to_minutes", True),
    }
    fields |= changes.pop("fields", {})
    content = {
        "records_at": "items",
        "next_page_at": "next_cursor",
        "page_argument": "cursor",
        "catalog_id_from": "service",
        "match": "exact",
        "kind": "other",
        "duplicate_key": ["id"],
        "items_at": None,
        "item_fields": [],
    }
    drafted = [
        DraftField(name=name, from_field=field[0], convert=field[1], optional=field[2])
        for name, field in fields.items()
        if field
    ]
    return Draft(**{**content, **changes}, fields=drafted)


@pytest.fixture
def model(tmp_path, monkeypatch):
    """A list of drafts, used one after the other, then right ones. Remembers requests and questions."""
    model = {"drafts": [], "requests": [], "questions": [], "answer": "n"}
    folder = tmp_path / "plans"
    shutil.copytree(plans.PLANS_DIR, folder)
    monkeypatch.setattr(plans, "PLANS_DIR", folder)
    monkeypatch.setattr(servers, "clock", lambda: datetime(2026, 12, 27, 12, tzinfo=UTC))

    async def ask(client, shape, system, human):
        model["requests"].append(human)
        answer = model["drafts"].pop(0) if model["drafts"] else make_draft()
        if isinstance(answer, Exception):
            raise answer
        return answer, Usage(10, 10)

    def answer_question(question):
        model["questions"].append(question)
        return model["answer"]

    monkeypatch.setattr(draft_plan, "ask", ask)
    monkeypatch.setattr("builtins.input", answer_question)
    return model


def run(words=TOOL, server=servers.test_server):
    """The command, with a server of this program instead of the address."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(draft_plan, "Client", lambda address: Client(server))
        return asyncio.run(draft_plan.run(draft_plan.read_options(words)))


# --- what the AI may see ---


def test_description_has_no_contents():
    record = {
        "key": "K-1",
        "owner": "Mirela Tornqvist",
        "severity": "High",
        "is_open": True,
        "hours": 1.5,
        "due": "2026-12-27",
        "created": "2026-12-27T10:00:00+05:30",
        "without_zone": "2026-12-27T10:00:00",
        "tags": ["secret"],
        "none": None,
    }
    text = describe_answer({"items": [record, {**record, "severity": "Low", "due": None}], "next": ""})
    assert text.splitlines() == [
        "items: list",
        "items[].key: text",
        "items[].owner: text",
        "items[].severity: text, values: High, Low",
        "items[].is_open: true or false",
        "items[].hours: number",
        "items[].due: date or empty",
        "items[].created: time with time zone",
        "items[].without_zone: text",
        "items[].tags: list",
        "items[].tags[]: text",
        "items[].none: empty",
        "next: empty",
    ]


@pytest.mark.parametrize(
    "values",
    [
        ["High", "CVE-2099-10001"],
        ["High", "a@b.example"],
        ["High", "x" * 31],
        [f"value {number}" for number in range(11)],
    ],
)
def test_values_that_are_not_sent(values):
    assert describe_answer({"items": [{"status": value} for value in values]}) == "items: list\nitems[].status: text"


def test_request_has_no_contents(model):
    run()
    [request] = model["requests"]
    assert "items[].status: text, values: Blocked, In progress, Open" in request
    for content in ("TEST-1", "test-checkout", "Check number", "contoso", "2026"):
        assert content not in request


def test_prompt_names_all_converters():
    assert [line.split(":")[0] for line in CONVERTER_HELP.splitlines()] == list(CONVERTERS)
    prompt = draft_plan.make_prompt()
    assert "- other: required: id, title; optional: status, due_at, minutes" in prompt
    assert "{" not in prompt


# --- drafting ---


def test_right_draft_is_saved_but_not_approved(model, capsys):
    before = {path.name: path.read_bytes() for path in plans.PLANS_DIR.iterdir()}
    assert run()
    plan, problems = plans.read_plan("test")
    assert problems == []
    assert (plan.version, plan.kind, plan.arguments) == (1, "other", {"days": 30})
    assert plans.plan_status("test") == "not approved"
    after = {path.name: path.read_bytes() for path in plans.PLANS_DIR.iterdir() if path.name != "test.yaml"}
    assert after == before
    shown = capsys.readouterr().out
    assert "Saved, but not approved." in shown
    assert shown.count('"catalog_id"') == 5
    assert "reporter" not in shown


def test_wrong_draft_is_corrected(model):
    model["drafts"] = [make_draft(fields={"title": ("reporter_email", "text", False)})]
    assert run()
    assert "title: reporter_email can hold a person." in model["requests"][1]
    assert "YOUR LAST DRAFT" in model["requests"][1]


def test_wrong_twice_is_not_saved(model, capsys):
    wrong = make_draft(records_at="records")
    model["drafts"] = [wrong, wrong]
    assert not run()
    assert len(model["requests"]) == 2
    assert not plans.plan_file("test").exists()
    assert "records_at: records is no list of records." in capsys.readouterr().out


def test_no_usable_answer(model):
    model["drafts"] = [UnusableAnswer(Usage(1, 1))]
    assert run()
    assert "There was no usable answer." in model["requests"][1]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"next_page_at": "next"}, "next_page_at: the answer has no next."),
        ({"page_argument": "page"}, "page_argument: page doesn't take the next page."),
        ({"page_argument": "services"}, "page_argument: services doesn't take the next page."),
        ({"catalog_id_from": "team"}, "catalog_id_from: not every record has a team."),
        ({"fields": {"title": ("name", "text", False)}}, "title: the records have no field name."),
        ({"fields": {"title": None}}, "title: is missing."),
        ({"fields": {"due_at": ("due", "end_of_day", False)}}, "due_at: a value is missing or can't be converted."),
        (
            {"fields": {"minutes": ("downtime_hours", "minutes", True)}},
            "minutes: a value is missing or can't be converted.",
        ),
        ({"kind": "web_scan"}, "items: needed for web_scan."),
        ({"duplicate_key": ["item_key"]}, "duplicate_key: item_key is not a field of the plan."),
    ],
)
def test_problems_of_a_draft(model, changes, problem):
    model["drafts"] = [make_draft(**changes)]
    run()
    assert problem in model["requests"][1]


def test_same_field_twice(model):
    twice = make_draft()
    twice.fields.append(twice.fields[0])
    model["drafts"] = [twice]
    run()
    assert "id: is there 2 times." in model["requests"][1]


# --- questions and messages ---


def test_existing_plan_is_replaced_only_after_a_question(model):
    run()
    first = plans.plan_file("test").read_bytes()
    assert not run()
    assert plans.plan_file("test").read_bytes() == first
    assert len(model["requests"]) == 1  # the question comes before the cost
    model["answer"] = "y"
    assert run()
    assert plans.read_plan("test")[0].version == 2


def test_new_version_of_an_approved_plan_is_not_approved(model):
    model["answer"] = "y"
    run()
    plans.approve("test")
    assert plans.is_approved("test")
    run()
    assert plans.plan_status("test") == "changed"


def test_tool_that_may_write(model):
    server = MCPServer("other")

    @server.tool()
    async def list_items(
        services: list[str] | None = None, days: int = 1, cursor: str | None = None
    ) -> servers.TestItems:
        """Doesn't say that it only reads."""
        raise AssertionError("must not be called")

    assert not run(server=server)
    assert "only reads" in model["questions"][0]
    assert model["requests"] == []


@pytest.mark.parametrize(
    ("words", "message"),
    [
        ([*WORDS, "--tool", "nothing", "--ids-argument", "services"], "There is no tool nothing."),
        ([*WORDS, "--tool", "list_items", "--ids-argument", "teams"], "list_items has no argument teams."),
        ([*TOOL[:-1], '{"weeks": 3}'], "list_items has no argument weeks."),
        ([*WORDS, "--tool", "list_items"], "Name the argument"),
        ([*TOOL[:-1], '{"days": "many"}'], "The tool reported an error."),
    ],
)
def test_messages(model, words, message):
    with pytest.raises(Stop, match=message):
        run(words)
    assert model["requests"] == []


def test_without_a_tool_they_are_listed(model, capsys):
    assert not run(WORDS)
    assert "list_items(services, days, cursor): Checks" in capsys.readouterr().out


@pytest.mark.parametrize(
    "words",
    [
        ["--source", "../icm", *WORDS[2:]],
        [*WORDS[:4], "--schedule", "sometimes"],
        [*TOOL[:-1], "[1]"],
        [*TOOL[:-1], json.dumps({"days": [1]})],
    ],
)
def test_wrong_command(words):
    with pytest.raises(SystemExit):
        draft_plan.read_options(words)
