"""Docs Helper as a multi-agent LangGraph workflow, hosted in Foundry.

Three agents pass the question along a graph:
    researcher (Microsoft Learn MCP) -> writer (team notes) -> reviewer
The reviewer either approves (-> publisher, the answer is returned)
or asks for fixes (-> back to the writer).
"""

import os, pathlib
from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_azure_ai.agents.hosting import ResponsesHostServer
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.constants import TAG_HIDDEN, TAG_NOSTREAM
from langgraph.graph import START, END, MessagesState, StateGraph


# ROOT_DIR = agents/04.docs-helper-langgraph; settings come from the repo-root .env
ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]
load_dotenv(ROOT_DIR.parent.parent / ".env")

# Contoso team conventions, read once at startup (None if the file is missing)
NOTES_FILE = ROOT_DIR / "agent" / "knowledge" / "team_notes.md"
NOTES = NOTES_FILE.read_text() if NOTES_FILE.exists() else None

MAX_REVIEWS = 3  # after this many reviews, publish the latest draft even if the reviewer still wants fixes


##### Define the tools
# @tool turns a Python function into a tool the model can call (the docstring is its description)
@tool
def search_team_notes(topic: str) -> str:
    """Return Contoso's internal Azure conventions (naming, tags, ...) for the given topic."""
    # The notes file is small, so return all of it and let the model pick what applies to the topic.
    return NOTES or "No team notes available."

# Microsoft Learn MCP server, called by the model through the Responses API's built-in MCP tool.
# (langchain-mcp-adapters would run the MCP client here instead, but it needs mcp<2, which
# conflicts with agent-framework-foundry-hosting in the shared pyproject.toml.)
learn_tools = [{
    "type": "mcp",
    "server_label": "mslearn",
    "server_url": "https://learn.microsoft.com/api/mcp",
    "allowed_tools": ["microsoft_docs_search", "microsoft_docs_fetch"],
    "require_approval": "never",
}]


##### Define the model and the agents
credential = DefaultAzureCredential()
project = AIProjectClient(endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=credential)
model = ChatOpenAI(
    model=os.environ.get("FOUNDRY_CHAT_MODEL_DEPLOYMENT", "gpt-5.4-mini"),
    api_key=get_bearer_token_provider(credential, "https://ai.azure.com/.default"),
    base_url=str(project.get_openai_client().base_url),
    use_responses_api=True,  # required for the MCP tool above
)

researcher = create_agent(model, tools=learn_tools, name="researcher",
                          system_prompt=(
                            "Find the Azure facts that the question needs on Microsoft Learn. "
                            "List each fact with its Learn URL."))
writer = create_agent(model, tools=[search_team_notes], name="writer",
                      system_prompt=(
                        "Write the answer from the research. Keep the Learn URL next to each fact you use. "
                        "Apply Contoso conventions from search_team_notes. "
                        "If the reviewer asked for fixes, rewrite the answer with those fixes. "
                        "Reply with the answer only: no notes about the review, and never the words APPROVED or FIXES."))
# The reviewer gets the team notes too, otherwise it cannot check Contoso conventions.
reviewer = create_agent(model, tools=[search_team_notes], name="reviewer",
                        system_prompt=(
                            "Check the latest answer for two things only: "
                            "1) every Azure fact from Microsoft Learn cites a Learn URL "
                            "(Contoso conventions come from the team notes and need no URL, "
                            "so an answer that only states Contoso conventions passes this check); "
                            "2) if the answer names a concrete Azure resource, the name follows Contoso conventions "
                            "(placeholders such as <rg-name> are fine, and the answer does not need Contoso names). "
                            "Use search_team_notes to look up the conventions. "
                            "Ignore wording, style, link placement and anything outside these two checks. "
                            "Report a fix only if you can quote the sentence that breaks a check; otherwise approve. "
                            "Your first line must be exactly APPROVED or FIXES. "
                            "If FIXES, list each quoted sentence and its fix below it."))


##### Define the graph state and nodes
# The state is a TypedDict: keys a node does not return keep their value, and defaults are not
# supported, so optional keys are read with .get(). `messages` (from MessagesState) holds the
# conversation; the host reads the answer from its last message.
class State(MessagesState):
    research: str
    draft: str
    review: str
    review_count: int


def question(state: State) -> str:
    return state["messages"][-1].text


def approved(state: State) -> bool:
    return state.get("review", "").strip().startswith("APPROVED")


async def ask(agent, *parts: str) -> str:
    """Send the non-empty parts to an agent as one user message and return its final reply."""
    content = "\n\n".join(p for p in parts if p)
    # The Responses host forwards every AIMessage on LangGraph's "messages" stream to the caller.
    # Keep the inner agents off it: TAG_NOSTREAM hides their model tokens, TAG_HIDDEN hides the
    # messages their own nodes return. Only publish()'s message reaches the caller.
    result = await agent.ainvoke({"messages": [{"role": "user", "content": content}]},
                                 config={"tags": [TAG_NOSTREAM, TAG_HIDDEN]})
    return result["messages"][-1].text


async def research(state: State) -> dict:
    return {"research": await ask(researcher, question(state))}


async def write(state: State) -> dict:
    draft = await ask(writer,
                      "Question:\n" + question(state),
                      "Research:\n" + state["research"],
                      "Previous draft:\n" + state["draft"] if state.get("draft") else "",
                      "Reviewer fixes:\n" + state["review"] if state.get("review") else "")
    return {"draft": draft}


async def review(state: State) -> dict:
    verdict = await ask(reviewer, "Question:\n" + question(state), "Answer:\n" + state["draft"])
    return {"review": verdict, "review_count": state.get("review_count", 0) + 1}


##### Define the edge condition
# Decides where the reviewer's output goes: the returned value is the next node's name.
def route(state: State) -> str:
    if approved(state) or state.get("review_count", 0) >= MAX_REVIEWS:
        return "publisher"
    return "writer"


def publish(state: State) -> dict:
    if approved(state):
        answer = state["draft"]
    else:
        answer = f"Not approved after {state.get('review_count', 0)} reviews. Latest draft:\n{state['draft']}"
    # Appended to `messages`, which is what the Responses host returns to the caller
    return {"messages": [AIMessage(content=answer)]}


builder = StateGraph(State)
builder.add_node("researcher", research)
builder.add_node("writer", write)
builder.add_node("reviewer", review)
builder.add_node("publisher", publish)
builder.add_edge(START, "researcher")
builder.add_edge("researcher", "writer")
builder.add_edge("writer", "reviewer")
builder.add_conditional_edges("reviewer", route, ["writer", "publisher"])
builder.add_edge("publisher", END)
graph = builder.compile()

# Serve the workflow over the Responses API (port 8088 locally, and in the Foundry container)
if __name__ == "__main__":
    ResponsesHostServer(graph).run(port=8088)
