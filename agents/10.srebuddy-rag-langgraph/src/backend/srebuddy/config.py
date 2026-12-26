"""Settings and limits. Everything that can be tuned is here."""

import json
import os
import subprocess
from pathlib import Path

import tiktoken
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parents[3]  # src/backend/srebuddy/config.py -> 10.srebuddy-rag-langgraph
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

PROJECT_ENDPOINT = env("FOUNDRY_PROJECT_ENDPOINT", "AZURE_AI_PROJECT_ENDPOINT")
CHAT_MODEL = env("FOUNDRY_CHAT_MODEL_DEPLOYMENT", "AZURE_AI_CHAT_DEPLOYMENT")
JUDGE_MODEL = env("FOUNDRY_JUDGE_MODEL_DEPLOYMENT", "AZURE_AI_JUDGE_DEPLOYMENT")
OPENAI_ENDPOINT = env("AZURE_OPENAI_ENDPOINT")
EMBEDDING_MODEL = env("AZURE_AI_EMBEDDING_DEPLOYMENT")
SEARCH_ENDPOINT = env("AZURE_SEARCH_ENDPOINT")
COSMOS_ENDPOINT = env("AZURE_COSMOS_ENDPOINT")
COSMOS_DATABASE = env("AZURE_COSMOS_DATABASE")

INDEX_NAME = "srebuddy-v1"
EMBEDDING_DIMENSIONS = 1024  # not AZURE_AI_EMBEDDING_DIMENSIONS, which says 3072
DATA_DIR = PROJECT_DIR / "data"  # outside src/
DRAFTS_DIR = PROJECT_DIR / ".drafts"
SOURCES = ("wiki", "sharepoint")  # the only folders ever loaded; never "_eval"

AGENTICAI_APPS = ("AgenticAI News", "AgenticAI Options", "AgenticAI Remedy")
APPLICATIONS = ("Meridian", "StockAdvisor", "JobSearch", "Northwind", *AGENTICAI_APPS)
INACTIVE_STATUSES = ("Deprecated", "Superseded")

CHUNK_TARGET_TOKENS = 500
CHUNK_MAX_TOKENS = 800
NEAREST_VECTORS = 50
MAX_CHUNKS = 8
MAX_CHUNKS_PER_DOCUMENT = 3
MAX_SEARCHES = 2
MAX_DRAFTS = 2
COMPRESS_AFTER_TURNS = 8
COMPRESS_AFTER_TOKENS = 4000
KEEP_TURNS = 4
KEEP_TOKENS = 2000
SUMMARY_MAX_TOKENS = 500
MAX_DELETE_SHARE = 0.20
LOCK_MINUTES = 10
MAX_QUESTION_CHARS = 8000

CODE_VERSION = code_version()
ENCODING = tiktoken.get_encoding("o200k_base")


def count_tokens(text: str) -> int:
    """The length of a text in model tokens."""
    return len(ENCODING.encode(text, disallowed_special=()))
