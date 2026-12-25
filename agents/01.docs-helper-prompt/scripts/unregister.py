import json, os, pathlib, time, yaml
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from dotenv import load_dotenv


# 1. Load settings, the agent name and the test cases.
ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]      # agents/docs-helper
load_dotenv(ROOT_DIR.parent.parent / ".env")
cfg = yaml.safe_load((ROOT_DIR / "agent.yaml").read_text())
agent_name=cfg["name"]

print("Project Name: ", os.environ["FOUNDRY_PROJECT_ENDPOINT"])

project = AIProjectClient(credential=DefaultAzureCredential(),
    endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"])

try:
    project.agents.delete(agent_name=agent_name)
    print(f"Unregistered agent '{agent_name}' from Foundry project.")
except Exception as e:
    print(f"Failed to unregister agent '{agent_name}': {e}")
