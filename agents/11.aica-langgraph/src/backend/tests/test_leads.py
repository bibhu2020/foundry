"""The lead score and the consent rule."""

from datetime import UTC, datetime

import pytest
from aica.leads import POINTS, apply_consent, hide_missed_company, score
from aica.models import Message

from tests.samples import LABELS


def make_labels(company="Fabrikam Robotics"):
    """Labels that name the company in every text."""
    return LABELS | {
        "summary": "Fabrikam Robotics asked for a price.",
        "feedback": [{"text": "Fabrikam finds the portal slow."}],
        "buying": {"signals": ["asks_price", "names_quantity"], "company": company},
        "answers": {
            "unsupported": [{"claim": "Fabrikam Robotics gets a discount."}],
            "missing_topics": [{"topic": "discounts for Fabrikam"}],
        },
    }


def test_score():
    assert score([]) == 0
    assert score(["asks_price", "names_date", "asks_price"]) == 40
    assert score(list(POINTS)) == 100


def test_with_consent():
    labels = make_labels()
    apply_consent(labels, True, ["Fabrikam Robotics"])
    assert (labels["buying"]["company"], labels["buying"]["score"]) == ("Fabrikam Robotics", 40)


def test_without_consent():
    labels = make_labels()
    apply_consent(labels, False, [])
    assert (labels["buying"]["company"], labels["buying"]["score"]) == (None, None)
    assert labels["buying"]["signals"] == ["asks_price", "names_quantity"]
    assert "Fabrikam" not in str(labels)


@pytest.mark.parametrize("may_contact", [True, False])
@pytest.mark.parametrize(
    ("company", "companies"),
    [
        ("Fabrikam Robotics", []),  # only the model has found it
        ("", ["Fabrikam Robotics"]),  # only masking has found it
        ("Fabrikam", ["Fabrikam Robotics"]),
        ("Fabrikam Robotics", ["Fabrikam"]),
    ],
)
def test_company_in_no_text(may_contact, company, companies):
    labels = make_labels(company)
    apply_consent(labels, may_contact, companies)
    texts = str(labels | {"buying": None})
    assert "Fabrikam" not in texts and "Robotics" not in texts
    assert labels["summary"] == "[COMPANY] asked for a price."


def test_no_company_mentioned():
    labels = make_labels("")
    apply_consent(labels, True, [])
    assert labels["buying"]["company"] is None


def test_no_buying_interest():
    labels = LABELS | {"summary": "Fabrikam asked."}
    apply_consent(labels, True, ["Fabrikam"])
    assert (labels["summary"], labels["buying"]) == ("[COMPANY] asked.", None)


def hide(company, may_contact=False):
    texts = ["We at Fabrikam Robotics need Microsoft 365", "Thanks, Fabrikam"]
    messages = [Message(1, "customer", text, datetime(2026, 12, 14, tzinfo=UTC), []) for text in texts]
    return [message.text for message in hide_missed_company(messages, {"company": company}, may_contact)]


def test_missed_company():
    assert hide("Fabrikam Robotics") == ["We at [COMPANY] need Microsoft 365", "Thanks, [COMPANY]"]


def test_company_stays_with_consent():
    assert hide("Fabrikam Robotics", may_contact=True)[1] == "Thanks, Fabrikam"


@pytest.mark.parametrize("company", ["", " ", "Microsoft", "microsoft"])
def test_nothing_to_hide(company):
    assert hide(company)[0] == "We at Fabrikam Robotics need Microsoft 365"


def test_vendor_is_not_the_customers_company():
    labels = make_labels("Microsoft") | {"summary": "Microsoft was asked for a price."}
    apply_consent(labels, True, [])
    assert (labels["buying"]["company"], labels["summary"]) == (None, "Microsoft was asked for a price.")
