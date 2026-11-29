import os, pathlib, yaml
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from dotenv import load_dotenv

AGENT_DIR = pathlib.Path(__file__).resolve().parents[1]      # agents/docs-helper
load_dotenv(AGENT_DIR.parent.parent / ".env")
cfg = yaml.safe_load((AGENT_DIR / "agent.yaml").read_text())
uses_mcp = any(tool["type"] == "mcp" for tool in cfg.get("tools", []))

project = AIProjectClient(credential=DefaultAzureCredential(),
    endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"])

openai = project.get_openai_client(agent_name=cfg["name"])
response = openai.responses.create(
    input="How do I enable workload identity on an existing AKS cluster?"
)

kinds = [item.type for item in response.output]
print(f"Response kinds: {kinds}")
print(f"Response content: {response.output_text}")

assert response.output_text.strip(), "empty response from agent"

if uses_mcp:
    assert "mcp_call" in kinds, "the MCP tool was not called in the response"
    assert "learn.microsoft.com" in response.output_text, "no learn link invoked in the response"
print("PASS")

            