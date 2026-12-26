"""Replacing personal data."""

import asyncio
from datetime import UTC, datetime

import pytest
from aica import masking
from aica.config import LANGUAGE_MAX_CHARS
from aica.models import Conversation, Message

from tests.fakes import FakeLanguage

MUST_MASK = [
    *("dana.w@fabrikam.example", "MS-4471-88213", "ms-4471-88213", "0098-77123-55", "8812345567"),
    *("3f2a9c1e-77aa-4b1e-9c55-0a1b2c3d4e5f", "4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111"),
    *("3782 822463 10005", "10.2.3.4", "+1 425 555 0142", "(425) 555-0142", "425-555-0142", "425.555.0142"),
    *("+44 20 7946 0958", "INV20260044", "SUB-99120", "55-0192-771", "ord-2026-99814"),
]
MUST_STAY = [
    *("2026-12-01", "2026-12-01T10:15:00Z", "2025-2026", "2026-W51", "$1,299.00", "1299.00", "1,000,000 requests"),
    *("99.95%", "Windows 11 24H2", "version 1.29.4", "10.0.19045.3803", "Surface Pro 9", "Microsoft 365 E5"),
    *("0x80070005", "KB5034441", "CVE-2026-12345", "ISO 27001", "ISO-27001", "AADSTS50076", "Standard_D4s_v5"),
    *("E16-8ds", "SQL2019", "Excel2021", "AZ-104", "HTTP 502", "BGP 65515", "TLS 1.2", "24/7"),
]


def mask(monkeypatch, texts, found, may_contact=False):
    """Mask a conversation with these texts. `found` is what Azure Language finds."""
    language = FakeLanguage(found)
    monkeypatch.setattr(masking, "language", language)
    time = datetime(2026, 12, 14, tzinfo=UTC)
    messages = [Message(number, "customer", text, time, []) for number, text in enumerate(texts, start=1)]
    conversation = Conversation("ask-microsoft", "c-1", True, may_contact, messages)
    return asyncio.run(masking.mask(conversation))


def texts_of(masked):
    return [message.text for message in masked.messages]


@pytest.mark.parametrize("value", MUST_MASK)
def test_rules_mask(monkeypatch, value):
    [text] = texts_of(mask(monkeypatch, [f"it is {value}, ok"], {}))
    assert text.startswith("it is [") and text.endswith("], ok")


@pytest.mark.parametrize("value", MUST_STAY)
def test_rules_leave_alone(monkeypatch, value):
    assert texts_of(mask(monkeypatch, [f"it is {value}, ok"], {})) == [f"it is {value}, ok"]


def test_our_rule_wins(monkeypatch):
    masked = mask(monkeypatch, ["order MS-4471-88213"], {"MS-4471-88213": "PhoneNumber"})
    assert texts_of(masked) == ["order [ACCOUNT_OR_ORDER]"]


def test_name_in_other_messages(monkeypatch):
    texts = ["I'm Dana Whitfield", "Thanks Dana", "ask dana whitfield", "Danaher is a company", "O'Dell and Whitfield"]
    masked = mask(monkeypatch, texts, {"Dana Whitfield": "Person"})
    assert texts_of(masked) == [
        "I'm [PERSON]",
        "Thanks [PERSON]",
        "ask [PERSON]",
        "Danaher is a company",
        "O'Dell and [PERSON]",
    ]


@pytest.mark.parametrize("name", ["Will", "Mark", "Grace"])
def test_names_that_are_words(monkeypatch, name):
    sentence = f"{name} this work?"
    masked = mask(monkeypatch, [f"I'm {name} Okafor", sentence, "Okafor here"], {f"{name} Okafor": "Person"})
    assert texts_of(masked) == ["I'm [PERSON]", sentence, "[PERSON] here"]


def test_emojis_keep_the_positions(monkeypatch):
    masked = mask(monkeypatch, ["👋🏽 hi, Dana here 🎉"], {"Dana": "Person"})
    assert texts_of(masked) == ["👋🏽 hi, [PERSON] here 🎉"]


def test_company_without_consent(monkeypatch):
    masked = mask(monkeypatch, ["I work at Fabrikam Robotics", "Fabrikam grows"], {"Fabrikam Robotics": "Organization"})
    assert texts_of(masked) == ["I work at [COMPANY]", "[COMPANY] grows"]
    assert masked.companies == []


def test_company_with_consent(monkeypatch):
    found = {"Fabrikam Robotics": "Organization"}
    masked = mask(monkeypatch, ["I work at Fabrikam Robotics"], found, may_contact=True)
    assert texts_of(masked) == ["I work at Fabrikam Robotics"]
    assert masked.companies == ["Fabrikam Robotics"]


def test_known_names_stay(monkeypatch):
    found = {"AKS": "Organization", "Copilot": "Person", "AWS": "Organization"}
    assert texts_of(mask(monkeypatch, ["AKS, Copilot or AWS"], found)) == ["AKS, Copilot or AWS"]


def test_harmless_words_of_store_assistant_stay(monkeypatch):
    text = "Is the Surface Laptop in blue sold here? I sent the invite from Sharing."
    found = {"blue": "Organization", "Sharing": "Organization"}
    assert texts_of(mask(monkeypatch, [text], found)) == [text]


def test_words_that_are_no_names_stay(monkeypatch):
    found = {"sales": "Organization", "im": "Organization", "Azure Kubernetes": "Organization"}
    text = "im asking sales about Azure Kubernetes"
    assert texts_of(mask(monkeypatch, [text], found)) == [text]


def test_categories(monkeypatch):
    found = {
        "colleague": "PersonType",
        "yesterday": "DateTime",
        "A1234567": ("USUKPassportNumber", 0.85),
        "B7654321": ("USUKPassportNumber", 0.7),
        "Maybe": ("Person", 0.4),
        "14 Larkspur Lane": "Address",
    }
    [text] = texts_of(mask(monkeypatch, ["Maybe colleague yesterday A1234567 B7654321 14 Larkspur Lane"], found))
    assert text == "Maybe colleague yesterday [ID_NUMBER] B7654321 [ADDRESS]"


def test_long_text_is_split_at_a_sentence(monkeypatch):
    sentence = "This is a sentence. "
    text = sentence * 400 + "I'm Dana."
    pieces = masking.split_text(text)
    assert "".join(piece for _, piece in pieces) == text
    assert all(len(piece) <= LANGUAGE_MAX_CHARS for _, piece in pieces)
    assert pieces[0][1].endswith("sentence. ")
    masked = mask(monkeypatch, [text], {"Dana": "Person"})
    assert texts_of(masked)[0].endswith("I'm [PERSON].")
    assert masked.usage.language_records == 9  # 5 and 4 records of up to 1,000 characters


def test_long_text_without_spaces():
    pieces = masking.split_text("x" * (LANGUAGE_MAX_CHARS + 1))
    assert [len(piece) for _, piece in pieces] == [LANGUAGE_MAX_CHARS, 1]


def test_groups_of_five_without_empty_texts(monkeypatch):
    masked = mask(monkeypatch, ["a", "", "b", "c", "d", "e", "f"], {})
    assert [len(texts) for texts in masking.language.calls] == [5, 1]
    assert texts_of(masked) == ["a", "", "b", "c", "d", "e", "f"]


def test_error_of_the_service(monkeypatch):
    monkeypatch.setattr(FakeLanguage, "answer", lambda self, text: type("Error", (), {"is_error": True}))
    with pytest.raises(masking.MaskingError) as error:
        mask(monkeypatch, ["Dana Whitfield"], {})
    assert "Dana" not in str(error.value)
    assert error.value.usage.language_records == 1


def test_single_text(monkeypatch):
    monkeypatch.setattr(masking, "language", FakeLanguage({"Dana Whitfield": "Person", "Fabrikam": "Organization"}))
    text = "Did Dana Whitfield of Fabrikam write? Dana's order is MS-4471-88213."
    masked = asyncio.run(masking.mask_text(text))
    assert masked == "Did [PERSON] of [COMPANY] write? [PERSON]'s order is [ACCOUNT_OR_ORDER]."
