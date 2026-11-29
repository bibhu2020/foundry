import os, pathlib, sys, hashlib, io, time, yaml, zipfile, json, subprocess
from dotenv import load_dotenv
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import CodeConfiguration, HostedAgentDefinition, ProtocolVersionRecord
from azure.identity import DefaultAzureCredential

ROOT_DIR = pathlib.Path(__file__).resolve().parents[1]      # agents/docs-helper-hosted
# Zip every file under agent/ (the code Foundry runs), in memory.
AGENT_DIR = ROOT_DIR / "agent"
# AGENT_DIR = pathlib.Path(__file__).resolve().parents[1]  / "agent"
load_dotenv(ROOT_DIR.parent.parent / ".env")
cfg = yaml.safe_load((ROOT_DIR / "agent.yaml").read_text())

# Generate requirements.txt from the root pyproject.toml.
subprocess.run(
    ["uv", "export", "--quiet", "--no-dev", "--no-hashes", "--format", "requirements-txt",
     "--output-file", str(AGENT_DIR / "requirements.txt")],
    cwd=ROOT_DIR.parent.parent,   # Repository root, where pyproject.toml and uv.lock live
    check=True,
)

buffer = io.BytesIO()
with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
    for f in sorted(AGENT_DIR.iterdir()):
        if f.is_file() and f.name != "agent.yaml":
            zf.write(f, arcname=f.name)

code_zip = buffer.getvalue()
print(f"code zip: {len(code_zip):,} bytes")
code_zip_sha256 = hashlib.sha256(code_zip).hexdigest()   # Foundry checks the upload against this

# with zipfile.ZipFile(io.BytesIO(code_zip)) as zf:
#     print(f"Zipped {len(zf.namelist())} file(s) from {AGENT_CODE_DIR.name}/ ({len(code_zip)} bytes):")
#     for name in zf.namelist():
#         print(f"  {name}")
# print(f"sha256: {code_zip_sha256}")

project = AIProjectClient(
    endpoint=os.environ.get("FOUNDRY_PROJECT_ENDPOINT"),
    credential=DefaultAzureCredential()
)

agent = project.agents.create_version_from_code(
    agent_name=cfg["name"],
    description=cfg["description"],
    metadata={"git_sha": os.environ.get("GITHUB_SHA", "local")[:12]}, 
    code=("agent-code.zip", code_zip, "application/zip"),
    code_zip_sha256=code_zip_sha256,
    definition=HostedAgentDefinition(
        code_configuration=CodeConfiguration(
            runtime=cfg["runtime"],
            entry_point=cfg["entry_point"],
            dependency_resolution="remote_build"
        ),
        cpu=str(cfg["cpu"]),
        memory=str(cfg["memory"]),
        protocol_versions=[ProtocolVersionRecord(protocol="responses", version="2.0.0")],
        environment_variables=cfg.get("environments") or {}
    ),
)

print(f"Created {agent.name} version {agent.version}, building.....")

while True:
    status = project.agents.get_version(agent_name=agent.name, agent_version=agent.version).status
    if status == "active":
        break
    if status == "failed":
        sys.exit("system provision failed.")
    time.sleep(10)

print(f"Agent {agent.name} version {agent.version} is live")