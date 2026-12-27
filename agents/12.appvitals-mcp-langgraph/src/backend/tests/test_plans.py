"""Collection plans: checks and approval. Changes are made in a copy."""

import shutil

import pytest
from appvitals import plans
from appvitals.config import SOURCES


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A copy of the plans."""
    copy = tmp_path / "plans"
    shutil.copytree(plans.PLANS_DIR, copy)
    monkeypatch.setattr(plans, "PLANS_DIR", copy)
    return copy


def change(folder, source, old, new):
    file = folder / f"{source}.yaml"
    text = file.read_text()
    assert old in text
    file.write_text(text.replace(old, new, 1))


def test_the_six_plans():
    assert set(plans.load_plans()) == set(SOURCES)
    assert [plans.plan_status(source) for source in SOURCES] == ["approved"] * 6


def test_one_character_changed(folder):
    change(folder, "icm", "created_within_days: 30", "created_within_days: 31")
    assert plans.plan_status("icm") == "changed"
    assert not plans.is_approved("icm")
    assert plans.is_approved("slo")


def test_only_line_endings_changed(folder):
    file = folder / "icm.yaml"
    file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
    assert plans.is_approved("icm")


def test_not_approved(folder):
    (folder / "approvals.json").unlink()
    assert plans.plan_status("icm") == "not approved"


@pytest.mark.parametrize(
    ("source", "old", "new", "problem"),
    [
        ("icm", "  title:", "  headline:", "title: is missing."),
        ("icm", "  title:", "  headline:", "headline: unknown field."),
        ("icm", "convert: severity_number", "convert: guess", "severity: unknown converter guess."),
        ("icm", "from: root_cause", "from: contact_name", "cause: contact_name can hold a person."),
        ("ado", "from: title", "from: AssignedTo", "title: AssignedTo can hold a person."),
        ("icm", "convert: text}", "convert: text, optional: true}", "id: must not be optional."),
        ("icm", "[id]", "[number]", "duplicate_key: number is not a field of the plan."),
        ("icm", "[id]", "[]", "duplicate_key: at least one field is needed."),
        ("icm", "source: icm", "source: slo", "source must be icm, like the name of the file."),
        ("icm", "kind: incident", "kind: web_scan", "items: needed for web_scan."),
        ("web", "kind: web_scan", "kind: other", "items: allowed only for web_scan."),
        ("web", "first_seen:", "seen:", "first_seen: is missing."),
        ("web", "from: issue_id", "from: reporter", "id: reporter can hold a person."),
        (
            "icm",
            "catalog_id_from: owning_team",
            "catalog_id_from: contact",
            "catalog_id_from: contact can hold a person.",
        ),
    ],
)
def test_problems(folder, source, old, new, problem):
    change(folder, source, old, new)
    assert problem in plans.read_plan(source)[1]
    assert plans.plan_status(source) == "wrong"
    assert source not in plans.load_plans()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("kind: incident", "kind: weather"),
        ("schedule: hourly", "schedule: daily 25:00"),
        ("schedule: hourly", "schedule: sometimes"),
        ("match: exact", "match: roughly"),
        ("version: 1", "version: 1\nextra: 1"),
        ("version: 1", "version: ["),
    ],
)
def test_file_that_is_no_plan(folder, old, new):
    change(folder, "icm", old, new)
    plan, problems = plans.read_plan("icm")
    assert plan is None
    assert problems


@pytest.mark.parametrize(("answer", "status"), [("n", "changed"), ("", "changed"), ("y", "approved")])
def test_approve(folder, monkeypatch, capsys, answer, status):
    change(folder, "icm", "created_within_days: 30", "created_within_days: 31")
    monkeypatch.setattr("builtins.input", lambda question: answer)
    plans.approve("icm")
    assert "created_within_days: 31" in capsys.readouterr().out
    assert plans.plan_status("icm") == status


def test_approve_a_wrong_plan(folder, monkeypatch):
    change(folder, "icm", "convert: severity_number", "convert: guess")
    monkeypatch.setattr("builtins.input", lambda question: "y")
    before = (folder / "approvals.json").read_text()
    plans.approve("icm")
    assert (folder / "approvals.json").read_text() == before


def test_changed_while_reading(folder, monkeypatch):
    def answer(question):
        change(folder, "icm", "created_within_days: 30", "created_within_days: 99")
        return "y"

    monkeypatch.setattr("builtins.input", answer)
    plans.approve("icm")
    assert plans.plan_status("icm") == "changed"
