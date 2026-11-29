import os, pathlib, sys
from agent_framework import (Agent, MCPStreamableHTTPTool, tool)
from agent_framework.foundry import FoundryChatClient
from agent_framework_foundry_hosting import ResponsesHostServer
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv


ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]  
# print(f"ROOT_DIR: {ROOT_DIR}")   
load_dotenv(ROOT_DIR.parent.parent / ".env")

NOTES = (ROOT_DIR / "agent" / "knowledge" / "team_notes.md").read_text() if (ROOT_DIR / "agent" / "knowledge" / "team_notes.md").exists() else None
# print(f"NOTES: {NOTES[:100]}")  # Print the first 100 characters of NOTES for debugging
INSTRUCTIONS = (ROOT_DIR / "agent" / "prompts" / "system.md").read_text() if (ROOT_DIR / "agent" / "prompts" / "system.md").exists() else None

@tool
def search_team_notes(topic: str) -> str:
    """Search contoso's internal azure conventions for a topic, such as naming or tags."""
    if NOTES is None:
        return "No team notes available."
    hits = [p for p in NOTES.split("\n\n") if topic.lower() in p.lower()]
    return "\n\n".join(hits) if hits else f"No notes found for topic '{topic}'."

mslearn = MCPStreamableHTTPTool(
    name="mslearn",
    url="https://learn.microsoft.com/api/mcp",
    allowed_tools=["microsoft_docs_search", "microsoft_docs_fetch"]
)

client = FoundryChatClient(
    project_endpoint=os.environ.get("FOUNDRY_PROJECT_ENDPOINT"),
    credential=DefaultAzureCredential(),
    model=os.environ.get("FOUNDRY_CHAT_MODEL_DEPLOYMENT", "gpt-5.4-mini")
)

agent = Agent(
    client=client,
    tools=[search_team_notes, mslearn],
    instructions=INSTRUCTIONS,
    name="docs-helper-hosted",
)

if __name__ == "__main__":
    ResponsesHostServer(agent).run()

    