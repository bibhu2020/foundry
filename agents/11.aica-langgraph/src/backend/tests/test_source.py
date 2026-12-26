"""Reading a bot's records."""

import copy
from datetime import UTC, datetime, timedelta

import pytest
from aica import source

RAW = {
    "id": "c-1",
    "bot": "ask-microsoft",
    "status": "ended",
    "consentToContact": True,
    "_ts": 1,
    "messages": [
        {"role": "user", "ts": "2026-12-14T10:00:00+00:00", "text": "Hi", "citations": []},
        {"role": "assistant", "ts": "2026-12-14T11:01:00+01:00", "text": "Hello", "citations": ["https://a.example/x"]},
    ],
}


def changed(**fields):
    return copy.deepcopy(RAW) | fields


def changed_message(**fields):
    raw = copy.deepcopy(RAW)
    raw["messages"][0] |= fields
    return raw


def read(raw):
    return source.to_conversation("ask-microsoft", raw)


def test_ask_microsoft():
    conversation = read(RAW)
    assert (conversation.bot, conversation.id) == ("ask-microsoft", "c-1")
    assert conversation.ended and conversation.may_contact
    assert [(m.number, m.role, m.text) for m in conversation.messages] == [(1, "customer", "Hi"), (2, "bot", "Hello")]
    assert conversation.messages[1].sent_at == datetime(2026, 12, 14, 10, 1, tzinfo=UTC)
    assert conversation.messages[1].cited_pages == ["https://a.example/x"]


@pytest.mark.parametrize("value", [None, False, "true", 1])
def test_consent_must_be_clear(value):
    assert not read(changed(consentToContact=value)).may_contact


def test_missing_consent_means_no():
    raw = changed()
    del raw["consentToContact"]
    assert not read(raw).may_contact


@pytest.mark.parametrize("field", ["role", "ts", "text"])
def test_missing_field(field):
    raw = copy.deepcopy(RAW)
    del raw["messages"][0][field]
    with pytest.raises(source.Unreadable) as error:
        read(raw)
    assert error.value.field == field


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        (changed(messages=None), "messages"),
        (changed(messages=[]), "messages"),
        (changed_message(ts="yesterday"), "ts"),
        (changed_message(ts="2026-12-14T10:00:00"), "ts"),
        (changed_message(role="system"), "role"),
    ],
)
def test_field_without_sense(raw, field):
    with pytest.raises(source.Unreadable) as error:
        read(raw)
    assert error.value.field == field


def test_unknown_bot():
    with pytest.raises(ValueError):
        source.to_conversation("other-bot", RAW)


def test_addresses_lose_their_extras():
    text = "see https://a.example/x?mail=dana#top, or https://b.example/y ok?"
    conversation = read(
        changed_message(text=text, citations=["https://a.example/x?user=1", "https://a.example/z#dana"])
    )
    assert conversation.messages[0].text == "see https://a.example/x or https://b.example/y ok?"
    assert conversation.messages[0].cited_pages == ["https://a.example/x", "https://a.example/z"]


def test_hash_changes_with_what_matters():
    original = source.content_hash(read(RAW))
    assert source.content_hash(read(changed_message(text="Hi!"))) != original
    assert source.content_hash(read(changed_message(ts="2026-12-14T10:00:01+00:00"))) != original
    assert source.content_hash(read(changed(consentToContact=False))) != original
    assert source.content_hash(read(changed_message(citations=["https://a.example/z"]))) != original


def test_hash_stays_with_other_fields():
    original = source.content_hash(read(RAW))
    assert source.content_hash(read(changed(locale="de-DE", _ts=99, status="active"))) == original


def test_finished():
    last = datetime(2026, 12, 14, 10, 1, tzinfo=UTC)
    still_open = read(changed(status="active"))
    assert source.is_finished(read(RAW), last)
    assert not source.is_finished(still_open, last + timedelta(minutes=29))
    assert source.is_finished(still_open, last + timedelta(minutes=30))
