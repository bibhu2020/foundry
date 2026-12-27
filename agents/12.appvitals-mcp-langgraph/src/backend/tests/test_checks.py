"""Cleaning of texts."""

import pytest
from appvitals.checks import clean_comment, hide_cve, hide_email, numbers_in, text_problems


@pytest.mark.parametrize(
    "text",
    [
        "CVE-2099-10001",
        "cve 2099 10001",
        "CVE_2099_10001",
        "CVE\u20112099\u201110001",
        "CVE209910001",
        "Cve - 2099 - 1000",
    ],
)
def test_cve_in_any_spelling(text):
    assert hide_cve(f"Fix for {text}, please") == "Fix for [hidden], please"


def test_other_numbers_stay():
    text = "We receive 2026 1234 requests, see item 2099-10001"
    assert hide_cve(text) == text


def test_email():
    assert hide_email("Ask a.b-c+d@mail.contoso.example.") == "Ask [email]."
    assert hide_email("5 @ 3 and @team") == "5 @ 3 and @team"


def test_comment():
    assert clean_comment("a@b.example says CVE-2099-10001 is wrong") == "[email] says [hidden] is wrong"


# --- texts of reports ---

FACTS = "Overall health 78, down 10 points from 88 to 78. 1,200 requests, 99.95% left."


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("One of the apps fell from 88 to 78.", [88, 78]),
        ("1,200 requests", [1200]),
        ("99.90% and 2.", [99.9, 2]),
        ("sixty-one, Twenty two, nineteen and ninety", [61, 22, 19, 90]),
        ("someone often wrote tension", []),
    ],
)
def test_numbers(text, numbers):
    assert sorted(float(number) for number in numbers_in(text)) == sorted(numbers)


@pytest.mark.parametrize(
    "text",
    [
        "Overall health is 78, down 10 points from 88.",
        "The Sev 2 incidents in the last 7 days, out of 100, within 60 minutes or 30-day windows.",
        "One application needs a look.",
        "1200 requests and 99.950% left.",
        "Windows 11 Portal fell on 21 December 2026.",
    ],
)
def test_right_texts(text):
    assert text_problems(text, FACTS, ["Windows 11 Portal", "21 December 2026", "Portal"]) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("  ", "The text is empty."),
        ("x" * 2001, "The text is too long."),
        ("Fix cve 2099 10001", "The text contains a CVE number."),
        ("Ask a@b.example", "The text contains an email address or a link."),
        ("See www.contoso.example", "The text contains an email address or a link."),
        ("It fell to 77.", "The number 77 is not in the facts."),
        ("There were three incidents.", "The number 3 is not in the facts."),
        ("There were 30 incidents.", "The number 30 is not in the facts."),  # only "30 days" is a fixed phrase
        ("99.96% left", "The number 99.96 is not in the facts."),
        ("Version 11 is out", "The number 11 is not in the facts."),  # only as part of the name
    ],
)
def test_wrong_texts(text, problem):
    assert problem in text_problems(text, FACTS, ["Windows 11 Portal"])


def test_same_problem_only_once():
    assert text_problems("77 and 77", FACTS, []) == ["The number 77 is not in the facts."]
