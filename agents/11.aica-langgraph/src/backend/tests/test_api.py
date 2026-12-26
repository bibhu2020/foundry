"""The backend API, with containers in memory."""

import asyncio
import json

import pytest
from aica import api, masking, reports, store
from azure.core.exceptions import AzureError, ClientAuthenticationError
from fastapi.testclient import TestClient

from tests.fakes import FakeLanguage
from tests.samples import LABELS, make_record

KEY = "ask-microsoft_c-1"
WEEK = "2026-W51"
CORRECTED = {
    "intent": "how_to",
    "outcome": "not_solved",
    "mood": "negative",
    "frustration": "high",
    "wrongly_declined": True,
    "wrongly_redirected": False,
}
NOTHING_ELSE = {"feedback": [], "signals": [], "unsupported": [], "missing_topics": []}
EXTRAS = {
    "feedback": [
        {"text": "Slow", "product": "aks", "type": "complaint", "severity": "high", "messages": [1], "confidence": 0.6},
        {"text": "A wish", "product": "aks", "type": "suggestion", "severity": "low", "messages": [1], "confidence": 1},
    ],
    "buying": {
        "signals": ["asks_price", "names_date"],
        "competitors": [],
        "product": "aks",
        "company": "Fabrikam",
        "messages": [1],
        "confidence": 0.9,
        "score": 40,
    },
    "answers": {
        "claims_checked": 4,
        "not_checked": 0,
        "unsupported": [{"claim": "first"}, {"claim": "second"}],
        "missing_topics": [{"topic": "one"}],
    },
}

client = TestClient(api.app, base_url="http://127.0.0.1:8100")


@pytest.fixture(autouse=True)
def world(containers, clock, monkeypatch):
    """One conversation that waits for a review."""
    monkeypatch.setattr(store, "local_user_id", lambda: "me")
    add(containers, status="review")
    return containers


def add(containers, id="c-1", **options):
    record = make_record(id, **options) | {"id": "record", "has_transcript": True}
    message = {"number": 1, "role": "customer", "text": "[PERSON] here", "sent_at": "", "cited_pages": []}
    transcript = {"id": "transcript", "conversation_key": record["conversation_key"], "messages": [message]}
    for item in (record, transcript):
        asyncio.run(containers["conversations"].upsert_item(item))


def add_report(containers, week=WEEK, keys=(KEY,)):
    report = {"id": week, "year": week[:4], "created_at": "2026-12-21T01:05:00+00:00", "figures": {}, "changes": None}
    report |= {"texts": {"executive": []}, "left_out_texts": [], "keys": list(keys)}
    asyncio.run(containers["reports"].upsert_item(report))


def record_of(containers, key=KEY):
    return containers["conversations"].items[key, "record"]


def review(labels=CORRECTED, etag=None, key=KEY):
    etag = etag or client.get(f"/api/conversations/{key}").json()["etag"]
    return client.post(f"/api/reviews/{key}", json={"etag": etag, "labels": NOTHING_ELSE | labels})


# --- who may ask ---


@pytest.mark.parametrize("headers", [{"host": "evil.example"}, {"origin": "http://127.0.0.1:8100"}])
def test_other_hosts_and_origins(headers):
    assert client.get("/api/status", headers=headers).status_code == 403


@pytest.mark.parametrize("path", ["/docs", "/openapi.json"])
def test_no_documentation_pages(path):
    assert client.get(path).status_code == 404


# --- status ---


def test_status(world):
    add(world, "c-2", status="held")
    add(world, "c-3", status="removed")
    add(world, "c-4", bot="test-bot", status="held")
    asyncio.run(store.save_pause("real", 15.0))
    asyncio.run(store.save_deletion("real", "ask-microsoft", 30, 60, confirmed=False))
    asyncio.run(store.save_run("real", "r1", store.now(), {}, 0.1, True))
    found = client.get("/api/status").json()
    assert found["paused_since"] and found["last_run"]
    assert found["deletions"] == [{"bot": "ask-microsoft", "missing": 30, "stored": 60}]
    assert [item["key"] for item in found["attention"]] == ["ask-microsoft_c-2", "ask-microsoft_c-3"]
    assert found["review_count"] == 1


def test_status_when_all_is_well(world):
    world["conversations"].items.clear()
    expected = {"last_run": None, "paused_since": None, "deletions": [], "attention": [], "review_count": 0}
    assert client.get("/api/status").json() == expected


# --- reports ---


def test_list_of_reports(world, clock):
    found = client.get("/api/reports").json()
    assert found["reports"] == []
    assert found["waiting"].startswith("There is no report for 2026-W51 yet.")
    asyncio.run(store.save_pause("real", 15.0))
    assert "paused" in client.get("/api/reports").json()["waiting"]
    clock.time = clock.time.replace(hour=0)
    assert "after Monday" in client.get("/api/reports").json()["waiting"]

    add_report(world, "2026-W50")
    add_report(world)
    found = client.get("/api/reports").json()
    assert [report["week"] for report in found["reports"]] == ["2026-W51", "2026-W50"]
    assert (found["reports"][0]["start"], found["reports"][0]["end"]) == ("2026-12-14", "2026-12-20")
    assert found["waiting"] is None


def test_open_report(world):
    assert client.get(f"/api/reports/{WEEK}").status_code == 404
    assert client.get("/api/reports/2026-51").status_code == 422
    add_report(world)
    found = client.get(f"/api/reports/{WEEK}").json()
    assert (found["week"], found["changed"], found["can_rebuild"]) == (WEEK, True, True)
    assert found["products"]["aks"] == "Azure Kubernetes Service"


def test_rebuild(world, monkeypatch):
    built = []

    async def create_report(week):
        built.append(week)

    monkeypatch.setattr(reports, "create_report", create_report)
    assert client.post(f"/api/reports/{WEEK}/rebuild").status_code == 404
    add_report(world)
    assert client.post(f"/api/reports/{WEEK}/rebuild").json()["week"] == WEEK
    add_report(world, keys=[KEY, "ask-microsoft_c-9"])
    response = client.post(f"/api/reports/{WEEK}/rebuild")
    assert (response.status_code, response.json()["text"]) == (409, api.CANT_REBUILD)
    assert built == [WEEK]


# --- conversations ---


def test_open_conversation(world):
    found = client.get(f"/api/conversations/{KEY}").json()
    assert found["messages"][0]["text"] == "[PERSON] here"
    assert found["record"]["labels"] == LABELS
    assert found["etag"] == record_of(world)["_etag"]
    assert "pricing" in found["choices"]["intent"]
    assert client.get("/api/conversations/ask-microsoft_c-9").status_code == 404
    assert client.get("/api/conversations/nonsense").status_code == 422


def test_user_is_not_shown(world):
    review()
    text = client.get(f"/api/conversations/{KEY}").text
    assert "reviewed_by" not in text
    assert json.loads(text)["record"]["reviewed"] is True


def test_remove(world):
    assert client.post(f"/api/conversations/{KEY}/remove").status_code == 204
    found = client.get(f"/api/conversations/{KEY}").json()
    assert (found["record"]["status"], found["record"]["labels"], found["messages"]) == ("removed", None, None)
    assert client.post("/api/conversations/ask-microsoft_c-9/remove").status_code == 404


# --- reviews ---


def test_list_of_reviews(world):
    add(world, "c-2")
    assert [record["conversation_key"] for record in client.get("/api/reviews").json()] == [KEY]


def test_review(world):
    assert review().status_code == 204
    record = record_of(world)
    assert (record["status"], record["reason"], record["reviewed_by"]) == ("counted", "", "me")
    assert record["labels"] == LABELS | CORRECTED
    assert record["has_transcript"]
    assert client.get("/api/reviews").json() == []


def test_review_can_not_change_anything_else(world):
    sneaky = CORRECTED | {"summary": "Dana called", "company": "Fabrikam", "confidence": {}, "evidence": {}}
    assert review(sneaky).status_code == 204
    assert record_of(world)["labels"] == LABELS | CORRECTED


def test_review_of_feedback_buying_and_answers(world):
    add(world, status="review", **EXTRAS)
    record_of(world)["may_contact"] = True
    better = {"number": 1, "product": "storage", "type": "complaint", "severity": "medium", "text": "Dana called"}
    rest = {"feedback": [better], "signals": ["names_date"], "unsupported": [1], "missing_topics": []}
    assert review(CORRECTED | rest).status_code == 204
    labels = record_of(world)["labels"]
    corrected = {"product": "storage", "type": "complaint", "severity": "medium"}
    assert labels["feedback"] == [EXTRAS["feedback"][1] | corrected]  # with its own text
    assert labels["buying"] == EXTRAS["buying"] | {"signals": ["names_date"], "score": 20}
    assert labels["answers"] == EXTRAS["answers"] | {"unsupported": [{"claim": "second"}], "missing_topics": []}


def test_review_can_not_add_anything(world):
    add(world, status="review", **EXTRAS)  # without consent
    item = {"number": 7, "product": "aks", "type": "complaint", "severity": "high"}
    rest = {"feedback": [item], "signals": ["asks_price", "asks_sales_contact"], "unsupported": [5, -1]}
    assert review(CORRECTED | rest).status_code == 204
    labels = record_of(world)["labels"]
    assert (labels["feedback"], labels["answers"]["unsupported"]) == ([], [])
    assert (labels["buying"]["signals"], labels["buying"]["score"]) == (["asks_price"], None)


def test_review_without_signals_ends_the_buying_interest(world):
    add(world, status="review", **EXTRAS)
    assert review().status_code == 204
    assert record_of(world)["labels"]["buying"] is None


def test_review_must_be_complete(world):
    etag = client.get(f"/api/conversations/{KEY}").json()["etag"]
    body = {"etag": etag, "labels": CORRECTED}  # an old page that knows nothing about feedback
    assert client.post(f"/api/reviews/{KEY}", json=body).status_code == 422


@pytest.mark.parametrize(
    "wrong",
    [
        {"intent": "nonsense"},
        {"mood": None},
        {"wrongly_declined": "perhaps"},
        {"signals": ["nonsense"]},
        {"feedback": [{"number": 0, "product": "nonsense", "type": "complaint", "severity": "high"}]},
    ],
)
def test_review_with_wrong_values(world, wrong):
    assert review(CORRECTED | wrong).status_code == 422
    assert record_of(world)["status"] == "review"


def test_review_of_a_changed_result(world):
    response = review(etag="old")
    assert (response.status_code, response.json()["text"]) == (409, api.CHANGED)
    world["conversations"].before_batch = lambda: store.forget_hash(KEY)  # a run is faster
    assert review().status_code == 409
    assert record_of(world)["status"] == "review"


def test_review_twice(world):
    assert review().status_code == 204
    assert review().status_code == 409
    assert review(etag="x", key="ask-microsoft_c-9").status_code == 404


# --- errors ---


@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (AzureError("Dana Whitfield"), 503, api.STORAGE_DOWN),
        (ClientAuthenticationError("Dana Whitfield"), 503, api.NOT_SIGNED_IN),
        (ValueError("Dana Whitfield"), 500, api.UNKNOWN_ERROR),
    ],
)
def test_errors(monkeypatch, caplog, error, status, text):
    async def fail(*args):
        raise error

    monkeypatch.setattr(store, "read_record", fail)
    response = client.get(f"/api/conversations/{KEY}")
    assert (response.status_code, response.json()["text"]) == (status, text)
    assert type(error).__name__ in caplog.text
    assert "Dana" not in caplog.text  # a message can contain text of a conversation


# --- chat ---


def test_chat(monkeypatch):
    asked = []

    async def answer(question, history):
        asked.append((question, history))
        return {"answer_id": "a", "paragraphs": [], "figures": None, "notes": [], "conversations": []}

    monkeypatch.setattr(api.chat, "answer", answer)
    turn = {"question": "How many?", "answer": "5"}
    found = client.post("/api/chat", json={"question": "Why?", "history": [turn]}).json()
    assert found["answer_id"] == "a" and found["products"]["aks"] == "Azure Kubernetes Service"
    assert asked == [("Why?", [turn])]
    for body in (
        {"question": "", "history": []},
        {"question": "x" * 2001, "history": []},
        {"question": "Why?", "history": [turn] * 4},
    ):
        assert client.post("/api/chat", json=body).status_code == 422
    assert len(asked) == 1


# --- leads ---


def add_lead(containers, id, score=40, company="Fabrikam", may_contact=True, **options):
    add(containers, id, buying=EXTRAS["buying"] | {"score": score, "company": company}, **options)
    containers["conversations"].items[f"ask-microsoft_{id}", "record"]["may_contact"] = may_contact


def test_leads(world):
    add_lead(world, "low", score=20, company=None)
    add_lead(world, "high", score=80)
    high, low = client.get("/api/leads").json()
    assert high == {
        "key": "ask-microsoft_high",
        "company": "Fabrikam",
        "score": 80,
        "signals": ["asks_price", "names_date"],
        "competitors": [],
        "product": "Azure Kubernetes Service",
        "ended_at": "2026-12-16T10:00:00+00:00",
    }
    assert (low["score"], low["company"]) == (20, None)


def test_only_leads_with_consent(world):
    # The container in memory ignores the conditions of the query, so this tests the check in code
    add_lead(world, "no-consent", may_contact=False)
    add_lead(world, "no-score", score=None)
    add_lead(world, "in-review", status="review")
    add_lead(world, "removed", status="removed")
    add(world, "no-interest")
    assert client.get("/api/leads").json() == []


def test_withdrawn_consent_ends_the_lead(world):
    add_lead(world, "c-2")
    asyncio.run(store.withdraw_consent("ask-microsoft_c-2"))
    assert client.get("/api/leads").json() == []


# --- ratings ---

ANSWER = {"kind": "answer", "target": "a" * 32, "stars": 2, "question": "Did Dana write?", "answer": "Dana did."}
ANSWER |= {"conversation_keys": [KEY]}


@pytest.fixture
def language(monkeypatch):
    language = FakeLanguage({"Dana": "Person"})
    monkeypatch.setattr(masking, "language", language)
    return language


def rate(**changes):
    return client.post("/api/ratings", json=ANSWER | changes)


def test_rate_a_report(world):
    rating = {"kind": "report", "target": WEEK, "stars": 4}
    assert client.post("/api/ratings", json=rating).status_code == 404
    add_report(world)
    assert client.get(f"/api/reports/{WEEK}").json()["stars"] is None
    assert client.post("/api/ratings", json=rating).status_code == 204
    assert client.get(f"/api/reports/{WEEK}").json()["stars"] == 4


def test_rate_an_answer(world, language):
    assert rate().status_code == 204
    [saved] = world["ratings"].items.values()
    assert (saved["question"], saved["answer"]) == ("Did [PERSON] write?", "[PERSON] did.")
    assert (saved["user_id"], saved["stars"], saved["conversation_keys"]) == ("me", 2, [KEY])
    client.post(f"/api/conversations/{KEY}/remove")
    assert not world["ratings"].items


def test_rate_an_answer_about_a_removed_conversation(world, language):
    client.post(f"/api/conversations/{KEY}/remove")
    assert rate().status_code == 404
    assert rate(conversation_keys=["ask-microsoft_gone"]).status_code == 404
    assert not world["ratings"].items


def test_rating_that_can_not_be_masked(world, language):
    language.fails = True
    found = rate()
    assert (found.status_code, found.json()["text"]) == (503, api.NOT_SAVED)
    assert not world["ratings"].items


@pytest.mark.parametrize(
    ("error", "text"), [(AzureError("x"), api.NOT_SAVED), (ClientAuthenticationError("x"), api.NOT_SIGNED_IN)]
)
def test_rating_that_can_not_be_saved(world, language, monkeypatch, error, text):
    async def fail(*args):
        raise error

    monkeypatch.setattr(store, "save_rating", fail)
    found = rate()
    assert (found.status_code, found.json()["text"]) == (503, text)


@pytest.mark.parametrize(
    "wrong",
    [
        {"stars": 0},
        {"stars": 6},
        {"kind": "other"},
        {"kind": "report"},  # the target isn't a week
        {"target": "x"},
        {"question": ""},
        {"answer": None},
        {"conversation_keys": ["no key"]},
        {"conversation_keys": [KEY] * 16},
    ],
)
def test_wrong_ratings(world, language, wrong):
    assert rate(**wrong).status_code == 422
    assert not world["ratings"].items
