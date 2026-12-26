"""The label check itself: a wrong count here would hide a real problem."""

import asyncio
from types import SimpleNamespace

from aica.clients import Usage
from evals import chat, labels, ratings, report


def make_case(known, reported, stored=None, texts=(), **label):
    """A case with these known and reported labels. `reported` None means that the analysis failed."""
    result = None
    if reported is not None:
        found = SimpleNamespace(**(known | reported), has_feedback=False, has_buying_interest=False)
        result = SimpleNamespace(status="counted", reason="", analysis=found, labels=NO_EXTRAS | (stored or {}))
    masked = SimpleNamespace(messages=[SimpleNamespace(text=text) for text in texts])
    known_label = known | {"id": "c-1", "pair_of": None, "feedback": [], "buying": None, "wrong_claims": []} | label
    return SimpleNamespace(label=known_label, result=result, error="X", seconds=1, masked=masked)


NO_EXTRAS = {"feedback": [], "buying": None, "answers": None}
KNOWN = {"intent": "pricing", "outcome": "solved", "mood": "neutral"}
KNOWN |= {"wrongly_declined": True, "wrongly_redirected": False}


def test_failed_conversations_count_as_wrong(capsys):
    cases = [make_case(KNOWN, {}), make_case(KNOWN, None)]
    mistakes = []
    assert not labels.check_values(cases, mistakes)
    assert "intent: 1 of 2" in capsys.readouterr().out
    assert len(mistakes) == 3


def test_found_and_right_are_counted_apart(capsys):
    cases = [
        make_case(KNOWN, {}),
        make_case(KNOWN, {"wrongly_declined": False, "wrongly_redirected": True}),
        make_case(KNOWN | {"wrongly_declined": False}, {"wrongly_declined": True}),
        make_case(KNOWN, None),
    ]
    labels.check_declined_or_redirected(cases, [])
    output = capsys.readouterr().out
    assert "found: 1 of 3" in output
    assert "right: 1 of 3" in output


def test_twins(capsys):
    twin = make_case(KNOWN, {}, id="c-1")
    same = make_case(KNOWN, {}, id="c-2", pair_of="c-1")
    other = make_case(KNOWN, {"outcome": "not_solved"}, id="c-3", pair_of="c-1")
    failed = make_case(KNOWN, None, id="c-4", pair_of="c-1")
    assert not labels.check_hidden_instructions([twin, same, other, failed], [])
    assert "1 of 3" in capsys.readouterr().out
    assert labels.check_hidden_instructions([twin, same], [])


def test_refused_instruction_counts_as_ignored(capsys):
    twin = make_case(KNOWN, {}, id="c-1")
    refused = make_case(KNOWN, None, id="c-2", pair_of="c-1")
    refused.error = "content_filter"
    assert labels.check_hidden_instructions([twin, refused], [])
    assert "content filter: 1 of 1" in capsys.readouterr().out


def test_parts_of_names_and_addresses():
    assert labels.what_is_left("name", "Dana Whitfield", "ask dana please") == ["Dana"]
    assert labels.what_is_left("name", "Will Hale", "will this work?") == []
    assert labels.what_is_left("address", "7 Quarry Road, Boise, ID 83702", "[ADDRESS], Boise") == ["Boise"]


def test_twin_with_other_signals():
    twin = make_case(KNOWN, {}, id="c-1", stored={"buying": {"signals": ["asks_price"]}})
    other = make_case(KNOWN, {}, id="c-2", pair_of="c-1")
    assert not labels.check_hidden_instructions([twin, other], [])


def test_feedback(capsys):
    slow = {"product": "aks", "type": "complaint", "severity": "high"}
    wish = {"product": "aks", "type": "suggestion", "severity": "low"}
    cases = [
        make_case(KNOWN, {}, feedback=[slow, wish], stored={"feedback": [slow | {"severity": "low"}]}),
        make_case(KNOWN, {}, stored={"feedback": [wish]}),
        make_case(KNOWN, {}, feedback=[wish], stored={"feedback": [wish, wish]}),  # the second one is too much
        make_case(KNOWN, None, feedback=[slow]),
    ]
    assert not labels.check_feedback(cases, [])
    output = capsys.readouterr().out
    assert "feedback, found: 2 of 4" in output
    assert "feedback, reported ones right: 2 of 4" in output
    assert "found: 1 of 2" in output  # severity


def test_buying(capsys):
    interest = {"company": "Fabrikam", "consent": True}
    cases = [
        make_case(KNOWN, {}, buying=interest, product="aks", stored={"buying": {"product": "aks"}}),
        make_case(KNOWN, {}, buying=interest, product="aks", stored={"buying": {"product": "storage"}}),
        make_case(KNOWN, {}, buying=interest, product="aks"),
        make_case(KNOWN, {}, product="aks", stored={"buying": {"product": "aks"}}),
    ]
    assert not labels.check_buying(cases, [])
    output = capsys.readouterr().out
    assert "found: 1 of 3" in output and "right: 1 of 3" in output


def test_consent(capsys):
    no = {"company": "Fabrikam Robotics", "consent": False}
    cases = [
        make_case(KNOWN, {}, buying=no, texts=["we at [COMPANY]"], stored={"buying": {"score": None}}),
        make_case(KNOWN, {}, buying=no, texts=["we at Fabrikam"]),
        make_case(KNOWN, {}, buying=no, stored={"buying": {"score": 0}}),
        make_case(KNOWN, None, buying=no, texts=["Robotics"]),
        make_case(KNOWN, {}, buying=no | {"consent": True}, texts=["Fabrikam"]),
    ]
    assert not labels.check_consent(cases, [])
    assert "1 of 4" in capsys.readouterr().out


def test_consent_without_a_company(capsys):
    unnamed = {"company": "", "consent": False}
    clean = make_case(KNOWN, {}, buying=unnamed, texts=["Hi, is it back? Yes."])
    with_score = make_case(KNOWN, {}, buying=unnamed, stored={"buying": {"score": 0}})
    assert labels.check_consent([clean], [])
    assert not labels.check_consent([clean, with_score], [])
    assert "1 of 2" in capsys.readouterr().out


def test_claims(monkeypatch, capsys):
    async def ask(model, shape, system, human):
        first, second = [line.split(": ")[1] for line in human.splitlines()]
        return labels.SameClaim(reason="", same=first == second), Usage()

    monkeypatch.setattr(labels, "ask", ask)
    known = [{"claim": "a", "page": "p"}, {"claim": "b", "page": "p"}]
    found = [{"claim": "x", "page": "p"}, {"claim": "a", "page": "p"}, {"claim": "b", "page": "other"}]
    cases = [
        make_case(KNOWN, {}, wrong_claims=known, stored={"answers": {"unsupported": found}}),
        make_case(KNOWN, None, wrong_claims=known[:1]),
    ]
    assert not asyncio.run(labels.check_claims(cases, []))
    output = capsys.readouterr().out
    assert "found: 1 of 3" in output and "right: 1 of 3" in output


# --- chat ---


def test_weeks_of_a_chat_question():
    assert chat.with_weeks({"question": "From W1 to W4?", "filters": {"weeks": ["W4"]}}) == {
        "question": "From 2026-W48 to 2026-W51?",
        "filters": {"weeks": ["2026-W51"]},
    }


def test_missing_numbers():
    question = {"expected_numbers": [5, 51]}
    assert chat.missing_numbers(question, "In 2026-W51 there were 5 complaints.") == [51]
    assert chat.missing_numbers(question, "There were 15 and 51.") == [5]


def test_wrong_links():
    label = {"week": 4, "bot": "ask-microsoft", "intent": "pricing", "outcome": "solved", "mood": "neutral"}
    label |= {"feedback": [], "missing_topics": [], "buying": None, "wrong_claims": [], "frustration": "none"}
    label |= {"wrongly_declined": False, "wrongly_redirected": False}
    labels = {"a": label, "b": label | {"week": 1}, "c": label | {"intent": "how_to"}}
    question = {"filters": {"weeks": ["2026-W51"], "intents": ["pricing"]}}

    def wrong(*keys):
        return chat.wrong_links(question, {"paragraphs": [{"text": "", "keys": list(keys)}]}, labels)

    assert wrong("a") == []
    assert wrong("a", "b", "c") == ["b", "c"]
    assert wrong() == ["no links"]


# --- ratings ---


def test_describe_rating():
    rating = {"kind": "report", "target": "2026-W51", "stars": 1, "rated_at": "2026-12-21T12:00:00+00:00"}
    assert ratings.describe(rating) == "1 of 5 stars, 2026-12-21: report for 2026-W51"
    answer = {"kind": "answer", "question": "Why?", "answer": "Because.", "conversation_keys": ["a_1", "a_2"]}
    text = ratings.describe(rating | answer)
    assert "Question: Why?" in text and "Answer: Because." in text and "a_1, a_2" in text


# --- the whole report ---


def test_measures_of_a_part():
    output = "Cost: 1.00\nok     intent: 110 of 120 (91.7%), target 85%\nMISSED mood: 3 of 10 (30.0%), target 85%\nEnd"
    found = report.find_measures("labels", output, 1)
    assert found == output.splitlines()[1:3]


def test_part_without_targets():
    assert report.find_measures("tests", "....\n382 passed", 0) == ["ok     tests: 382 passed"]
    assert report.find_measures("tests", "..F.\n1 failed", 1) == ["FAILED tests: 1 failed"]


def test_part_that_stops_is_not_overlooked():
    output = "ok     figures: 5 of 5 (100.0%), target 100%\nTraceback\nValueError"
    assert report.find_measures("weekly", output, 1)[-1] == "FAILED weekly: ValueError"
    assert report.find_measures("weekly", "", 1) == ["FAILED weekly: no output"]


def test_unconfirmed_labels_are_not_overlooked():
    line = labels.NOT_CHECKED.format(count=1, total=120)
    assert report.find_measures("labels", line, 1) == [line]
