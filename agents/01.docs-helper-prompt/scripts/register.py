import os, pathlib, yaml
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import PromptAgentDefinition, MCPTool
from dotenv import load_dotenv


AGENT_DIR = pathlib.Path(__file__).resolve().parents[1]      # agents/docs-helper
load_dotenv(AGENT_DIR.parent / ".env")                         # agents/.env (FOUNDRY_PROJECT_ENDPOINT)
cfg = yaml.safe_load((AGENT_DIR / "agent.yaml").read_text())    
agent_name=cfg["name"]
description=cfg.get("description")
model=cfg.get("model", "gpt-5.4-mini")
instructions = (AGENT_DIR / cfg["instructions_file"]).read_text() if "instructions_file" in cfg else None   
tools = [
    MCPTool(**{k: v for k, v in tool.items() if k != "type"}) 
    for tool in cfg.get("tools", []) if tool["type"] == "mcp"
]

project = AIProjectClient(credential=DefaultAzureCredential(), 
    endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"])

agent = project.agents.create_version(
    agent_name=agent_name,
    description=description,
    metadata={"git_sha": os.environ.get("GITHUB_SHA", "local")[:12]},  
    definition=PromptAgentDefinition(
        model=model,
        instructions=instructions,
        tools=tools
    )
)

print(f"Registered agent {agent.name} version {agent.version} with ID {agent.id}")  
