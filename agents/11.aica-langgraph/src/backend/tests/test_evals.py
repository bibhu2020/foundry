"""The label check itself: a wrong count here would hide a real problem."""

from types import SimpleNamespace

from evals import labels


def make_case(known, reported, **label):
    """A case with these known and reported labels. `reported` None means that the analysis failed."""
    result = None
    if reported is not None:
        found = SimpleNamespace(**(known | reported), has_feedback=False, has_buying_interest=False)
        result = SimpleNamespace(status="counted", reason="", analysis=found)
    return SimpleNamespace(label=known | {"id": "c-1", "pair_of": None} | label, result=result, error="X", seconds=1)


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
