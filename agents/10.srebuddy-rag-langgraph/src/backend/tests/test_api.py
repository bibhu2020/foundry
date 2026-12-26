"""Tests for the backend API. The workflow and the storage are replaced."""

import json

import pytest
from azure.core.exceptions import AzureError, ClientAuthenticationError
from fastapi.testclient import TestClient
from httpx2 import Request, Response
from openai import RateLimitError
from srebuddy import api, store

from tests.samples import make_source

ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"
RESULT = {
    "answer_id": ID,
    "answer": "Restart it. [1]",
    "outcome": "answered",
    "sources": [make_source(1, "restart")],
    "searches": 1,
    "drafts": 1,
}
TURN = {"id": ID, "question": "Why?", "answer": "So.", "outcome": "answered", "sources": [], "query": "not shown"}

client = TestClient(api.app, base_url="http://127.0.0.1:8000")


class FakeGraph:
    """Sends these events, and raises the error at the end if there is one."""

    def __init__(self, error=None, saved=True, answers=True):
        self.error = error
        self.saved = saved
        self.answers = answers
        self.inputs = []

    async def astream(self, workflow_input, stream_mode):
        self.inputs.append(workflow_input)
        yield "custom", {"text": "Searching the documents"}
        if self.answers:
            yield "updates", {"publish": RESULT}
            yield "updates", {"save_turn": {"saved": self.saved}}
        if self.error:
            raise self.error
        yield "updates", {"compress": None}


@pytest.fixture(autouse=True)
def signed_in(monkeypatch):
    monkeypatch.setattr(store, "local_user_id", lambda: "me")


def ask(monkeypatch, graph: FakeGraph, **body) -> list[tuple[str, dict]]:
    """Ask a question, and return the events as (name, data)."""
    monkeypatch.setattr(api, "graph", graph)
    response = client.post("/api/chat", json={"question": "Why?", **body})
    assert response.status_code == 200
    events = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


# --- questions ---


def test_progress_comes_before_the_answer(monkeypatch):
    graph = FakeGraph()
    events = ask(monkeypatch, graph, conversation_id=OTHER_ID)
    assert [name for name, _ in events] == ["progress", "answer"]
    answer = events[1][1]
    assert (answer["answer_id"], answer["conversation_id"], answer["saved"]) == (ID, OTHER_ID, True)
    assert answer["sources"][0]["title"] == "Title of restart"
    assert graph.inputs[0]["user_id"] == "me"


def test_a_question_without_a_conversation_starts_one(monkeypatch):
    graph = FakeGraph()
    answer = ask(monkeypatch, graph)[-1][1]
    assert answer["conversation_id"] == graph.inputs[0]["conversation_id"]


def make_rate_limit_error() -> RateLimitError:
    return RateLimitError("busy", response=Response(429, request=Request("POST", "https://test.invalid")), body=None)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (AzureError("down"), api.SEARCH_DOWN),
        (ClientAuthenticationError("expired"), api.NOT_SIGNED_IN),
        (make_rate_limit_error(), api.MODEL_BUSY),
        (ValueError("a bug"), api.UNKNOWN_ERROR),
    ],
)
def test_each_error_has_its_message(monkeypatch, error, message):
    events = ask(monkeypatch, FakeGraph(error, answers=False))
    assert events[-1] == ("error", {"text": message})


def test_a_failed_compression_doesnt_replace_the_answer(monkeypatch):
    events = ask(monkeypatch, FakeGraph(AzureError("down")))
    assert [name for name, _ in events] == ["progress", "answer"]


def test_the_log_doesnt_contain_the_question(monkeypatch, caplog):
    ask(monkeypatch, FakeGraph(), question="my private question")
    assert "outcome=answered" in caplog.text
    assert "my private question" not in caplog.text


@pytest.mark.parametrize("question", ["", "   ", "x" * 8001])
def test_an_empty_or_too_long_question_is_refused(question):
    assert client.post("/api/chat", json={"question": question}).status_code == 422


# --- other websites ---


def test_another_host_or_website_is_refused():
    assert client.get("/api/conversations", headers={"Host": "evil.example:8000"}).status_code == 403
    assert client.get("/api/conversations", headers={"Origin": "http://127.0.0.1:3000"}).status_code == 403


# --- conversations ---


@pytest.fixture
def conversations(monkeypatch):
    async def load_conversation(user_id, conversation_id):
        if (user_id, conversation_id) == ("me", ID):
            return {"title": "Why?", "summary": "Earlier"}, [TURN]
        return None, []

    async def list_conversations(user_id):
        return [{"conversation_id": ID, "title": f"of {user_id}", "last_used_at": "2026-01-02"}]

    async def read_ratings(user_id, answer_ids):
        return {ID: 4}

    monkeypatch.setattr(store, "load_conversation", load_conversation)
    monkeypatch.setattr(store, "list_conversations", list_conversations)
    monkeypatch.setattr(store, "read_ratings", read_ratings)


def test_a_conversation_opens_with_its_stars(conversations):
    assert client.get("/api/conversations").json() == [{"id": ID, "title": "of me", "last_used_at": "2026-01-02"}]
    opened = client.get(f"/api/conversations/{ID}").json()
    assert (opened["title"], opened["summary"]) == ("Why?", "Earlier")
    turn = {"answer_id": ID, "question": "Why?", "answer": "So.", "outcome": "answered", "sources": [], "stars": 4}
    assert opened["turns"] == [turn]


def test_the_conversation_of_another_user_is_not_found(conversations, monkeypatch):
    monkeypatch.setattr(store, "local_user_id", lambda: "somebody else")
    assert client.get(f"/api/conversations/{ID}").status_code == 404


def test_storage_that_is_down_gives_a_message(monkeypatch):
    async def list_conversations(user_id):
        raise AzureError("down")

    monkeypatch.setattr(store, "list_conversations", list_conversations)
    response = client.get("/api/conversations")
    assert (response.status_code, response.json()) == (503, {"text": api.STORAGE_DOWN})


# --- ratings ---


def test_only_a_known_answer_can_be_rated(monkeypatch):
    saved = []

    async def save_rating(user_id, answer_id, stars):
        saved.append((user_id, answer_id, stars))
        return answer_id == ID

    monkeypatch.setattr(store, "save_rating", save_rating)
    assert client.post("/api/ratings", json={"answer_id": ID, "stars": 5}).status_code == 204
    response = client.post("/api/ratings", json={"answer_id": OTHER_ID, "stars": 1})
    assert (response.status_code, response.json()) == (404, {"text": api.NOT_RATEABLE})
    assert saved == [("me", ID, 5), ("me", OTHER_ID, 1)]


@pytest.mark.parametrize("stars", [0, 6, 2.5, "3", None])
def test_other_numbers_of_stars_are_refused(stars):
    assert client.post("/api/ratings", json={"answer_id": ID, "stars": stars}).status_code == 422


# --- documents ---


def test_a_document_opens_as_plain_text():
    response = client.get("/api/documents/wiki/general/restart-a-space-sop.md")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "path",
    [
        "_eval/questions.jsonl",
        "wiki/%2e%2e/_eval/questions.jsonl",
        "wiki/%2e%2e/%2e%2e/README.md",
        "wiki/%2Fetc%2Fpasswd",
        "wiki/general",
        "wiki/missing.md",
    ],
)
def test_nothing_outside_the_two_folders_opens(path):
    assert client.get(f"/api/documents/{path}").status_code == 404
