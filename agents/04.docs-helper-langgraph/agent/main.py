"""Docs Helper as a multi-agent workflow, hosted in Foundry.

Three agents pass the question along a graph:
    researcher (Microsoft Learn MCP) -> writer (team notes) -> reviewer
The reviewer either approves (-> publish, the answer is returned)
or asks for fixes (-> back to the writer).
"""

import os
import pathlib
from typing import Never

from agent_framework import (
    Agent,
    AgentExecutor,
    AgentExecutorResponse,
    MCPStreamableHTTPTool,
    Message,
    WorkflowBuilder,
    WorkflowContext,
    executor,
    tool,
)
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer, WorkflowTurn
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

# ROOT_DIR = agents/03.docs-helper-workflow; settings come from the repo-root .env
ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR.parent.parent / ".env")

# Contoso team conventions, read once at startup (None if the file is missing)
NOTES_FILE = ROOT_DIR / "agent" / "knowledge" / "team_notes.md"
NOTES = NOTES_FILE.read_text() if NOTES_FILE.exists() else None


##### Define the tools
# @tool turns a Python function into a tool the model can call (the docstring is its description)
@tool
def search_team_notes(topic: str) -> str:
    """Return Contoso's internal Azure conventions (naming, tags, ...) for the given topic."""
    # The notes file is small, so return all of it and let the model pick what applies to the topic.
    return NOTES or "No team notes available."


##### Define the edge conditions
# An edge condition receives the reviewer's response and decides whether that edge is followed.
MAX_REVIEWS = 3  # after this many reviews, publish the latest draft even if the reviewer still wants fixes


def starts_with(text: str, word: str) -> bool:
    # Tolerate leading spaces or markdown bold, e.g. "**APPROVED**"
    return text.strip().lstrip("*").startswith(word)


def done(r: AgentExecutorResponse) -> bool:
    # The conversation holds every reviewer reply so far, so count them there (no extra state needed)
    reviews = sum(1 for m in r.full_conversation if m.role == "assistant" and starts_with(m.text, "FIXES"))
    return starts_with(r.agent_response.text, "APPROVED") or reviews >= MAX_REVIEWS


def needs_fixes(r: AgentExecutorResponse) -> bool:
    return not done(r)


def latest_draft(r: AgentExecutorResponse) -> str:
    # The writer's latest answer is the last assistant text before the reviewer's own reply
    n = len(r.agent_response.messages)
    before_review = r.full_conversation[:-n] if n else r.full_conversation
    return next((m.text for m in reversed(before_review) if m.role == "assistant" and m.text), "")


##### Filter what the writer sees
# Keep the question, the researcher's facts, earlier drafts and the reviewer's fixes.
# Drop tool calls and tool results (the raw search text). Only the text is kept from each message,
# so no tool call is left without its result.
def text_only(messages: list[Message]) -> list[Message]:
    return [Message(role=m.role, contents=[m.text]) for m in messages if m.role in ("user", "assistant") and m.text]


##### Build the workflow (called once per request, so every request gets fresh objects)
def build_workflow(request=None):
    # One client to the model deployment in the Foundry project, shared by all three agents
    client = FoundryChatClient(
        project_endpoint=os.environ.get("FOUNDRY_PROJECT_ENDPOINT"),
        credential=DefaultAzureCredential(),
        model=os.environ.get("FOUNDRY_CHAT_MODEL_DEPLOYMENT", "gpt-5.4-mini"),
    )

    # Microsoft Learn MCP server, limited to its search and fetch tools
    mslearn = MCPStreamableHTTPTool(
        name="mslearn",
        url="https://learn.microsoft.com/api/mcp",
        allowed_tools=["microsoft_docs_search", "microsoft_docs_fetch"],
    )

    # Step 1: collects facts and Learn URLs
    researcher = Agent(
        client=client,
        name="researcher",
        tools=[mslearn],
        instructions=(
            "Find the Azure facts that the question needs on Microsoft Learn. "
            "List each fact with its Learn URL."
        ),
    )

    # Step 2: writes the answer and applies team conventions (also handles reviewer fixes)
    writer = Agent(
        client=client,
        name="writer",
        tools=[search_team_notes],
        instructions=(
            "Write the answer from the research. Keep the Learn URL next to each fact you use. "
            "Apply Contoso conventions from search_team_notes. "
            "If the reviewer asked for fixes, rewrite the answer with those fixes."
        ),
    )

    # Step 3: approves the answer or lists fixes; it has no tools
    reviewer = Agent(
        client=client,
        name="reviewer",
        instructions=(
            "Check the latest answer for two things only: "
            "1) every Azure fact from Microsoft Learn cites a Learn URL "
            "(Contoso conventions come from the team notes and need no URL, "
            "so an answer that only states Contoso conventions passes this check); "
            "2) if the answer names a concrete Azure resource, the name follows Contoso conventions "
            "(placeholders such as <rg-name> are fine, and the answer does not need Contoso names). "
            "Your first line must be exactly APPROVED or FIXES. "
            "If FIXES, list the fixes below it."
        ),
    )

    # By default each agent receives the whole conversation, including the long raw Learn search
    # results, which used up the model's tokens-per-minute limit. The writer gets a filtered copy instead.
    writer_step = AgentExecutor(writer, context_mode="custom", context_filter=text_only)

    # Final step: a plain function (no model). yield_output returns the writer's latest draft to the caller.
    # WorkflowContext[Never, str]: sends no messages to other steps, outputs a str.
    @executor(id="publish")
    async def publish(r: AgentExecutorResponse, ctx: WorkflowContext[Never, str]) -> None:
        await ctx.yield_output(latest_draft(r))

    # researcher -> writer -> reviewer -> publish (done) or back to writer (needs fixes)
    # Each step counts as one iteration: 3 + 2 per extra review + 1 for publish = 8 for MAX_REVIEWS = 3.
    workflow = (
        WorkflowBuilder(
            name="docs-helper-workflow",
            start_executor=researcher,  # receives the user's question
            max_iterations=10,  # safety limit, above the 8 steps the review cap allows
            output_from=[publish],  # only publish's output is returned to the caller
        )
        .add_edge(researcher, writer_step)
        .add_edge(writer_step, reviewer)
        .add_edge(reviewer, publish, condition=done)
        .add_edge(reviewer, writer_step, condition=needs_fixes)
        .build()  # checks the graph and returns a runnable Workflow
    )

    return workflow


##### Turn each Responses request into the workflow's input text
async def parse_response(request) -> WorkflowTurn:
    return WorkflowTurn(input=(await request.get_input_text()) or "")


# Serve the workflow over the Responses API (port 8088 locally, and in the Foundry container)
if __name__ == "__main__":
    ResponsesHostServer(workflow=build_workflow, parse_response=parse_response).run()
