import os, pathlib, sys, hashlib, io, time, yaml, zipfile, json, subprocess
from dotenv import load_dotenv
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import CodeConfiguration, HostedAgentDefinition, ProtocolVersionRecord
from azure.identity import DefaultAzureCredential

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]      # agents/docs-helper-hosted
AGENT_DIR = ROOT_DIR / "agent"
name=yaml.safe_load((ROOT_DIR / "agent.yaml").read_text())["name"]
load_dotenv(ROOT_DIR.parent.parent / ".env")


project = AIProjectClient(
    endpoint=os.environ.get("FOUNDRY_PROJECT_ENDPOINT"),
    credential=DefaultAzureCredential()
)

openai = project.get_openai_client(agent_name=name)

# response = openai.responses.create(input="what is the naming covention constoso use for key vault in eastus2")
# print(response.output_text)
# assert "docs-dev-eus2-kv" in response.output_text, "the custom tool (teams note) was not found"


response = openai.responses.create(input="how do I enable workload identity in an existing AKS cluster?")
print(response.output_text)
assert "learn.microsoft.com" in response.output_text, "microsoft mslearn tool was not used."
print("PASS")
