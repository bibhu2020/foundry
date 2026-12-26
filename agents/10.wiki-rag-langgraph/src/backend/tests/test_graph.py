"""Tests for the workflow. The model gives scripted replies, and the search finds given chunks."""

import asyncio
import random
import string

import pytest
from azure.core.exceptions import AzureError, ServiceRequestError
from srebuddy import search_index, store
from srebuddy.workflow import graph
from srebuddy.workflow.prompts import NewQuery, Understanding

from tests.samples import make_chunk, make_draft, make_statement, make_step

GOOD_DRAFT = make_draft(steps=[make_step("rm -rf /tmp/cache", [1])])
BAD_DRAFT = make_draft(steps=[make_step("rm -rf /", [1])])
NO_ANSWER = make_draft(answerable=False)


def understand_as(decision: str, query: str = "", clarifying_question: str = "") -> Understanding:
    return Understanding(
        decision=decision,
        query=query,
        applications=["Meridian"],
        exact_terms=[],
        include_inactive=False,
        clarifying_question=clarifying_question,
    )


SEARCH = understand_as("search", query="full question")
ASK = understand_as("ask", clarifying_question="Which application?")
OUT_OF_SCOPE = understand_as("out_of_scope")


class Services:
    """Stands in for the model, the search and the storage, and remembers what they were asked."""

    def __init__(self):
        self.replies = []  # what the model says next
        self.found = [make_chunk("restart")]  # what each search finds
        self.turns = []  # the conversation so far
        self.storage_is_down = False
        self.prompts = []
        self.searches = []
        self.saved_turns = []
        self.compressed = 0

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    async def ainvoke(self, messages):
        self.prompts.append(messages[-1][1])
        reply = self.replies.pop(0)
        assert isinstance(reply, self.schema)
        return reply

    async def find_chunks(self, query, applications, exact_terms, include_inactive):
        self.searches.append((query, applications))
        return self.found

    async def load_conversation(self, user_id, conversation_id):
        if self.storage_is_down:
            raise AzureError("down")
        return {"summary": "the summary"}, self.turns

    async def save_turn(self, user_id, conversation_id, turn):
        if self.storage_is_down:
            raise AzureError("down")
        self.saved_turns.append(turn)

    async def compress_conversation(self, user_id, conversation_id):
        self.compressed += 1


@pytest.fixture
def services(monkeypatch):
    services = Services()
    monkeypatch.setattr(graph, "chat", services)
    monkeypatch.setattr(graph, "answer_chat", services)
    monkeypatch.setattr(graph, "compress_conversation", services.compress_conversation)
    monkeypatch.setattr(search_index, "find_chunks", services.find_chunks)
    monkeypatch.setattr(store, "load_conversation", services.load_conversation)
    monkeypatch.setattr(store, "save_turn", services.save_turn)
    return services


def ask(services, replies: list, question: str = "Why is Meridian slow?") -> dict:
    """Run the whole workflow, and check that the model was asked exactly as often as expected."""
    services.replies = list(replies)
    workflow_input = {"messages": [("human", question)], "user_id": "me", "conversation_id": "c1"}
    result = asyncio.run(graph.build_graph().ainvoke(workflow_input))
    assert services.replies == []
    return result


# --- every way through the workflow ---


def test_a_normal_answer(services):
    result = ask(services, [SEARCH, GOOD_DRAFT])
    assert result["outcome"] == "answered"
    assert result["answer"] == "**What to do**\n\n1. Run this. [1]\n   ```bash\n   rm -rf /tmp/cache\n   ```"
    assert result["messages"][-1].text == result["answer"]
    assert services.searches == [("full question", ["Meridian"])]
    turn = services.saved_turns[0]
    assert turn["id"] == result["answer_id"]
    assert (turn["question"], turn["query"], turn["found"]) == ("Why is Meridian slow?", "full question", ["restart"])
    assert services.compressed == 0


def test_an_application_that_nobody_named_is_ignored(services):
    ask(services, [SEARCH, GOOD_DRAFT], question="Why is it slow?")
    assert services.searches == [("full question", [])]


def test_a_named_application_is_kept():
    guesses = ["AgenticAI News", "AgenticAI Options"]
    assert graph.keep_named(guesses, "The news app is down") == ["AgenticAI News"]


def test_out_of_scope(services):
    result = ask(services, [OUT_OF_SCOPE])
    assert result["outcome"] == "out_of_scope"
    assert result["sources"] == services.searches == []


def test_a_vague_question_gets_a_clarifying_question(services):
    result = ask(services, [ASK])
    assert (result["outcome"], result["answer"]) == ("needs_details", "Which application?")
    assert services.searches == []


def test_nothing_found_searches_once_more_and_then_gives_up(services):
    services.found = []
    result = ask(services, [SEARCH, NewQuery(query="other words")])
    assert result["outcome"] == "not_found"
    assert result["answer"] == "I couldn't find this in the documents."
    assert services.searches == [("full question", ["Meridian"]), ("other words", [])]


def test_no_answer_in_the_passages_searches_once_more(services):
    result = ask(services, [SEARCH, NO_ANSWER, NewQuery(query="other words"), GOOD_DRAFT])
    assert result["outcome"] == "answered"


def test_no_answer_after_two_searches_lists_the_closest_documents(services):
    result = ask(services, [SEARCH, NO_ANSWER, NewQuery(query="other words"), NO_ANSWER])
    assert result["outcome"] == "not_found"
    assert "closest documents" in result["answer"]
    assert len(result["sources"]) == 1


def test_a_draft_with_problems_is_written_again(services):
    result = ask(services, [SEARCH, BAD_DRAFT, GOOD_DRAFT])
    assert result["outcome"] == "answered"
    assert "Not an exact copy: rm -rf /" in services.prompts[-1]


@pytest.mark.parametrize(
    ("code", "expected"),
    [("`ls -l`", "ls -l"), ("ls -l", "ls -l"), ("echo `date`", "echo `date`"), ("`a` and `b`", "`a` and `b`")],
)
def test_backticks_around_a_whole_command_are_removed(code, expected):
    assert graph.remove_backticks(code) == expected


def test_two_drafts_with_problems_are_never_shown(services):
    result = ask(services, [SEARCH, BAD_DRAFT, BAD_DRAFT])
    assert result["outcome"] == "unverified"
    assert "rm -rf" not in result["answer"]
    assert len(result["sources"]) == 1


def test_a_long_conversation_is_compressed(services):
    services.turns = [{"question": "q", "answer": "a", "outcome": "answered"}] * 8
    ask(services, [SEARCH, GOOD_DRAFT])
    assert services.compressed == 1


# --- rules ---


@pytest.mark.parametrize("reply", [ASK, OUT_OF_SCOPE])
def test_never_two_clarifying_questions_in_a_row(services, reply):
    services.turns = [{"question": "It is down.", "answer": "Which one?", "outcome": "needs_details"}]
    result = ask(services, [reply, GOOD_DRAFT], question="Meridian")
    assert result["outcome"] == "answered"
    assert services.searches[0][0] == "It is down. Meridian"


def test_secrets_are_removed_before_the_first_model_call(services):
    token = "ghp_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))
    result = ask(services, [SEARCH, GOOD_DRAFT], question=f"Why does {token} fail?")
    assert "Why does [removed] fail?" in services.prompts[0]
    assert token not in str(services.prompts)
    assert token not in str(services.saved_turns)
    assert "treat it as leaked" in result["answer"]


def test_the_model_sees_the_summary_and_the_latest_turns(services):
    services.turns = [{"question": "earlier question", "answer": "earlier answer", "outcome": "answered"}]
    ask(services, [SEARCH, GOOD_DRAFT])
    assert "the summary" in services.prompts[0]
    assert "earlier answer" in services.prompts[0]
    assert "earlier answer" not in services.prompts[1]  # answers come only from the documents


def test_a_broken_connection_is_tried_once_more(services, monkeypatch):
    errors = [ServiceRequestError("connection reset")]

    async def find_chunks(*args):
        if errors:
            raise errors.pop()
        return await services.find_chunks(*args)

    monkeypatch.setattr(search_index, "find_chunks", find_chunks)
    assert ask(services, [SEARCH, GOOD_DRAFT])["outcome"] == "answered"

    errors += [ServiceRequestError("connection reset"), ServiceRequestError("connection reset")]
    with pytest.raises(ServiceRequestError):
        ask(services, [SEARCH])


def test_an_answer_without_storage(services):
    services.storage_is_down = True
    result = ask(services, [SEARCH, GOOD_DRAFT])
    assert result["outcome"] == "answered"
    assert "I can't see earlier messages" in result["answer"]
    assert result["saved"] is False
    assert services.compressed == 0


def test_passage_numbers_in_the_text_are_removed(services):
    services.found = [make_chunk("first", "unused"), make_chunk("restart", "Use `list[0]` here.")]
    draft = make_draft(short_answer=[make_statement("Use `list[0]` [2][1], then wait [1, 2].", [2])])
    assert ask(services, [SEARCH, draft])["answer"] == "Use `list[0]`, then wait. [1]"


def test_cited_sources_are_numbered_from_1(services):
    services.found = [make_chunk("first", "unused"), make_chunk("restart")]
    draft = make_draft(short_answer=[make_statement("Restart it.", [2])])
    result = ask(services, [SEARCH, draft])
    assert result["answer"] == "Restart it. [1]"
    assert [(source.number, source.title) for source in result["sources"]] == [(1, "Title of restart")]
