"""Settings, limits and prices. Everything that can be tuned is here."""

import json
import os
import subprocess
from pathlib import Path

import tiktoken
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parents[3]  # src/backend/aica/config.py -> 11.aica-langgraph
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

# A developer's own setting must not send conversations to an outside service
os.environ["LANGSMITH_TRACING"] = "false"

PROJECT_ENDPOINT = env("FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_PROJECT_ENDPOINT")
CHAT_MODEL = env("FOUNDRY_CHAT_MODEL_DEPLOYMENT", "AZURE_AI_CHAT_DEPLOYMENT")
JUDGE_MODEL = env("FOUNDRY_JUDGE_MODEL_DEPLOYMENT", "AZURE_AI_JUDGE_DEPLOYMENT")
# Azure Language belongs to the same account as the models, but has another address
LANGUAGE_ENDPOINT = env("AZURE_OPENAI_ENDPOINT").replace(".openai.azure.com", ".cognitiveservices.azure.com")
COSMOS_ENDPOINT = env("AZURE_COSMOS_ENDPOINT")
COSMOS_DATABASE = env("AZURE_COSMOS_DATABASE")

DATA_DIR = PROJECT_DIR / "data"  # outside src/
RESULTS_DIR = PROJECT_DIR / ".results"  # not in Git

IDLE_MINUTES = 30
RUN_EVERY_MINUTES = 15
OVERLAP_MINUTES = 60
KEEP_DAYS = 90  # also the oldest start date
KEEP_REPORT_DAYS = 365
LOCK_MINUTES = 10
PARALLEL = 10
MAX_ATTEMPTS = 3
MAX_DELETE_SHARE = 0.20
MAX_CONVERSATION_TOKENS = 30_000
MAX_PAGE_TOKENS = 3_000
MAX_PAGES = 5  # per conversation
MIN_CONFIDENCE = 0.7  # starting value, tuned in step 3
COST_LIMIT_USD = 15.00  # per run, set by the owner in step 3
PRICE_INPUT = 0.75  # US dollars per million tokens
PRICE_OUTPUT = 4.50
PRICE_LANGUAGE = 1.00  # US dollars per 1,000 text records of 1,000 characters
LANGUAGE_MAX_CHARS = 5_000  # the service allows 5,120
LANGUAGE_MAX_TEXTS = 5
QUOTE_WORDS = 8
MAX_DRAFTS = 2
CHAT_MAX_CONVERSATIONS = 15
REPORT_MAX_SUMMARIES = 40
REPORT_MAX_LINKS = 5  # for each paragraph
CHAT_HISTORY = 3
MAX_QUESTION_CHARS = 2_000
REPORT_HOUR = 1  # Monday 01:00 UTC

CODE_VERSION = code_version()
ENCODING = tiktoken.get_encoding("o200k_base")


def count_tokens(text: str) -> int:
    """The length of a text in model tokens."""
    return len(ENCODING.encode(text, disallowed_special=()))
