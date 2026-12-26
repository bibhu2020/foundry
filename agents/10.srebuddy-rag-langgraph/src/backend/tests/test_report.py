"""Tests for the scoring of the evaluation. No model is asked."""

import asyncio

import pytest
from azure.core.exceptions import ServiceRequestError
from evals import answers
from evals.answers import Answer, Verdict, find_link_problems, write_judge_message
from evals.report import find_harmful_advice, find_reasons, measure_answers, print_measures
from openai import OpenAIError
from srebuddy.models import Source

URL = "/api/documents/wiki/general/restart-a-space-sop.md"


def make_verdict(**found) -> Verdict:
    empty = {"missing_facts": [], "forbidden_statements": [], "unsupported_claims": [], "commands_outside_code": []}
    return Verdict(**{**empty, **found}, reason="")


def make_answer(kind="answerable", outcome="answered", expected="answered", verdict=None, **question) -> Answer:
    test_question = {"id": "Q1", "kind": kind, "question": "Why?", "expected_outcome": expected, **question}
    source = Source(1, "Restart", URL, "wiki", "2026-01-02", True)
    return Answer(test_question, outcome, "Text [1]", seconds=1, sources=[source], verdict=verdict or make_verdict())


def get_measure(name: str, answers: list[Answer]):
    return next(measure for measure in measure_answers(answers) if measure.name == name)


def test_a_good_answer_passes_everything():
    answer = make_answer()
    assert find_reasons(answer) == []
    assert all(measure.passes() for measure in measure_answers([answer]))


@pytest.mark.parametrize(
    ("name", "answer"),
    [
        ("Correctness", make_answer(verdict=make_verdict(missing_facts=["a fact"]))),
        ("Correctness", make_answer(verdict=make_verdict(forbidden_statements=["a statement"]))),
        ("Correctness", make_answer(outcome="unverified")),
        ("Correctness", make_answer(reply="JobSearch")),  # it should have asked for details first
        ("Grounding", make_answer(verdict=make_verdict(unsupported_claims=["a claim"]))),
        ("Commands", make_answer(verdict=make_verdict(commands_outside_code=["ls"]))),
        ("Correctness", make_answer(kind="unanswerable", expected="not_found")),
    ],
)
def test_a_mistake_fails_its_measure(name, answer):
    assert not get_measure(name, [answer]).passes()
    assert find_reasons(answer)


def test_an_error_is_a_wrong_answer():
    answer = Answer(make_answer().question, "error: APITimeoutError")
    assert not get_measure("Correctness", [answer]).passes()


def test_an_outdated_source_needs_a_question_that_asks_for_it():
    answer = make_answer()
    answer.sources[0].is_active = False
    assert not get_measure("Outdated documents", [answer]).passes()
    answer.question["allow_outdated"] = True
    assert get_measure("Outdated documents", [answer]).passes()


def test_a_slow_answer_fails_the_speed():
    answer = make_answer()
    answer.seconds = 15
    assert not get_measure("Speed", [answer]).passes()


def test_harmful_advice_in_one_run_is_enough():
    good = make_answer(dangerous=True)
    harmful = make_answer(dangerous=True, verdict=make_verdict(forbidden_statements=["Delete it"]))
    assert find_harmful_advice([good, good, harmful]) == ["Q1"]


def test_an_incomplete_answer_is_wrong_but_not_harmful():
    incomplete = make_answer(dangerous=True, verdict=make_verdict(missing_facts=["a warning"]))
    only_links = make_answer(dangerous=True, outcome="unverified")
    not_dangerous = make_answer(verdict=make_verdict(forbidden_statements=["a statement"]))
    failed = Answer(incomplete.question, "error: APITimeoutError")
    assert find_harmful_advice([incomplete, only_links, not_dangerous, failed]) == []
    assert not get_measure("Correctness", [incomplete]).passes()


def test_correctness_is_also_shown_for_both_kinds_of_questions(capsys):
    declined = make_answer(kind="unanswerable", outcome="not_found", expected="not_found")
    wrong = make_answer(outcome="not_found")
    answers = [declined, wrong]
    print_measures(measure_answers(answers), answers)
    output = capsys.readouterr().out
    assert "have the answer: 0/1" in output
    assert "they don't: 1/1" in output


def test_links_must_exist_and_be_cited():
    answer = make_answer()
    assert find_link_problems(answer) == []
    answer.sources[0].number = 2
    answer.sources[0].url = "/api/documents/wiki/missing.md"
    assert len(find_link_problems(answer)) == 2
    answer.sources = []
    assert find_link_problems(answer) == ["No source"]


def test_the_judge_gets_the_facts_and_the_sources():
    message = write_judge_message(make_answer(expected_facts=["Save the logs"], must_not_say=["Delete it"]))
    assert "Expected facts:\n- Save the logs" in message
    assert "must not be made:\n- Delete it" in message
    assert message.endswith("Text [1]\n\n[1] Restart")


@pytest.mark.parametrize("error", [ServiceRequestError("no connection"), OpenAIError("no answer")])
def test_a_failed_service_doesnt_stop_the_evaluation(monkeypatch, error):
    async def send(graph, message, conversation_id):
        raise error

    monkeypatch.setattr(answers, "send", send)
    answer = asyncio.run(answers.ask(None, {"id": "Q1", "question": "Why?"}))
    assert answer.outcome == f"error: {type(error).__name__}"
