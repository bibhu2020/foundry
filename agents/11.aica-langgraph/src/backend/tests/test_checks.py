"""Checks of written texts."""

import asyncio

import httpx
import openai
import pytest
from aica import checks
from aica.checks import Paragraph, Written
from aica.clients import UnusableAnswer, Usage

NAMES = ["Windows 11", "Microsoft 365", "Windows 11 Pro", "2026-W51"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12 of 40 asked about Windows 11 Pro in 2026-W51.", []),
        ("Complaints about microsoft 365 rose by 3.", []),
        ("There were 1,200 of them.", []),
        ("There were 13.", ["13"]),
        ("About 12.5 percent.", ["12.5"]),
        ("Windows 110 is new.", ["110"]),
        ("It is based on [C99] and [C98, C97].", []),
        ("None at all.", []),
    ],
)
def test_wrong_numbers(text, expected):
    assert checks.wrong_numbers(text, {"12", "40", "3", "1200"}, NAMES) == expected


def test_numbers_in_figures():
    figures = {"all": {"count": 12, "change": -3, "none": None}, "rows": [{"count": 4, "product": "x 99"}]}
    assert checks.numbers_in(figures) == {"12", "3", "4"}


def test_quotes_of_seven_and_eight_words():
    source = ["My cluster is stuck, and nobody there can help me today!"]
    assert not checks.has_quote("They said my cluster is stuck and nobody there.", source)
    assert checks.has_quote("They said: MY cluster is stuck - and nobody there can.", source)
    assert not checks.has_quote("", source)


def test_problems():
    written = Written(
        paragraphs=[
            Paragraph(text="There were 12.", refs=["C1"]),
            Paragraph(text="There were 13: one two three four five six seven eight", refs=["C1", "C9"]),
        ]
    )
    assert checks.problems(written, {"12"}, [], ["C1"], ["one two three four five six seven eight"]) == [
        "The number 13 is not in the figures.",
        "The reference C9 does not exist.",
        "Paragraph 2 quotes a conversation. Say it in your own words.",
    ]


def make_refusal():
    response = httpx.Response(400, request=httpx.Request("POST", "https://test.invalid"))
    return openai.BadRequestError("refused", response=response, body={"code": "content_filter"})


@pytest.mark.parametrize(
    ("answers", "expected", "calls"),
    [
        (["good"], "good", 1),
        (["bad", "good"], "good", 2),
        (["bad", "bad"], None, 2),
        ([UnusableAnswer(Usage(input_tokens=1)), "good"], "good", 2),
        ([make_refusal()], None, 1),
    ],
)
def test_second_draft(monkeypatch, answers, expected, calls):
    asked = []

    async def ask(model, shape, system, human):
        asked.append(human)
        answer = answers[len(asked) - 1]
        if isinstance(answer, Exception):
            raise answer
        return Written(paragraphs=[Paragraph(text=answer, refs=[])]), Usage(input_tokens=1)

    monkeypatch.setattr(checks, "ask", ask)

    def check(written):
        return ["It is bad."] if written.paragraphs[0].text == "bad" else []

    written, usage = asyncio.run(checks.write_checked(None, "system", "material", check))
    assert (written.paragraphs[0].text if written else None) == expected
    assert len(asked) == calls
    if answers[0] == "bad":
        assert asked[1].startswith("material\n\nYour last draft had these problems.")
        assert asked[1].endswith("It is bad.")
        assert usage.input_tokens == 2


def test_marks_in_a_sentence():
    def found(text):
        written = Written(paragraphs=[Paragraph(text=text, refs=["C1"])])
        return checks.problems(written, {"1", "2"}, [], ["C1", "C2"], [])

    assert found("C1 and C2 show these cases.") == [
        "Paragraph 1 contains the mark C1. Marks belong only into refs.",
        "Paragraph 1 contains the mark C2. Marks belong only into refs.",
    ]
    assert found("Two cases show this [C1, C2].") == []
