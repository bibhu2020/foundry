"""Cleaning of texts."""

import pytest
from appvitals.checks import clean_comment, hide_cve, hide_email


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
