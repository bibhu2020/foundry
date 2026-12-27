"""Settings and limits. Everything that can be tuned is here."""

import json
import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parents[3]  # src/backend/appvitals/config.py -> 12.appvitals-mcp-langgraph
REPO_ROOT = PROJECT_DIR.parents[1]


def default_azd_env() -> str:
    """The name of the azd environment in use, or "" if azd was never set up here."""
    file = REPO_ROOT / ".azure" / "config.json"
    if not file.exists():
        return ""
    return json.loads(file.read_text()).get("defaultEnvironment", "")


def env(*names: str) -> str:
    """The first of these environment variables that has a value. Stops the program if none has."""
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    raise SystemExit(f"Missing setting {' or '.join(names)}: run azd provision or fill in .env")


def git(*args: str) -> str:
    """The output of a git command, run in this repository."""
    result = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def code_version() -> str:
    """The short Git commit, plus "-dirty" if there are uncommitted changes."""
    commit = git("rev-parse", "--short", "HEAD")
    if git("status", "--porcelain"):
        return commit + "-dirty"
    return commit


load_dotenv(REPO_ROOT / ".env")  # first choice
load_dotenv(REPO_ROOT / ".azure" / default_azd_env() / ".env")  # fills gaps, never overrides

# A developer's own setting must not send our data to an outside service
os.environ["LANGSMITH_TRACING"] = "false"

PROJECT_ENDPOINT = env("FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_PROJECT_ENDPOINT")
CHAT_MODEL = env("FOUNDRY_CHAT_MODEL_DEPLOYMENT", "AZURE_AI_CHAT_DEPLOYMENT")
JUDGE_MODEL = env("FOUNDRY_JUDGE_MODEL_DEPLOYMENT", "AZURE_AI_JUDGE_DEPLOYMENT")
COSMOS_ENDPOINT = env("AZURE_COSMOS_ENDPOINT")
COSMOS_DATABASE = env("AZURE_COSMOS_DATABASE")

DATA_DIR = PROJECT_DIR / "data"  # outside src/
RESULTS_DIR = PROJECT_DIR / ".results"  # not in Git

ROLE = os.environ.get("APPVITALS_ROLE") or "everyone"  # simulates the role of the user
if ROLE not in ("everyone", "security"):
    raise SystemExit("APPVITALS_ROLE must be everyone or security")

SOURCES = ("icm", "slo", "ado", "s360", "governance", "web")  # the six of the first version
TICK_SECONDS = 60
LOCK_MINUTES = 5
ATTEMPT_WAITS = (2, 10)  # seconds before the second and third attempt
RETRY_MINUTES = 15  # after three failed attempts
COLLECT_SECONDS = 600  # one collection, all attempts together
REFRESH_SECONDS = 50  # one source while refreshing one application
MAX_PAGES = 200  # of one answer. More means that the paging is broken
SUSPICIOUS_SHARE = 0.5
KEEP_SNAPSHOT_DAYS = 90
KEEP_RUN_DAYS = 30
KEEP_UNKNOWN_DAYS = 90
KEEP_RESULT_MONTHS = 13  # results and feedback
MAX_UNKNOWN = 200  # records in the list. The count is always complete
PARALLEL = 10  # applications at a time
CACHE_SECONDS = 60
CHANGE_DAYS = 7
DUE_SOON_DAYS = 7
TREND_DAYS = 90
TOP_APPS = 5
REPORT_HOUR = 1  # UTC
REPORT_ATTEMPTS = 3
REPORT_RETRY_MINUTES = 60
MAX_DRAFTS = 2  # of an AI text or an AI plan
MAX_COMMENT_CHARS = 1_000
MAX_REASON_CHARS = 500
MAX_TEXT_CHARS = 2_000  # one text of a report
PRICE_INPUT = 0.75  # US dollars per million tokens
PRICE_OUTPUT = 4.50

CODE_VERSION = code_version()
