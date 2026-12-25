"""Tests for the password scan. All secrets are made up at run time, so that none is stored here."""

import asyncio
import random
import string

import pytest
from srebuddy.config import DATA_DIR, SOURCES
from srebuddy.ingest import extract
from srebuddy.ingest.folder import fetch, list_changes
from srebuddy.ingest.pipeline import find_secret_kinds
from srebuddy.secrets_scan import find_secrets, remove_secrets


def made_up(length: int) -> str:
    """Random letters and digits, with at least one of each."""
    return "a1" + "".join(random.choices(string.ascii_letters + string.digits, k=length - 2))


# The kind, the secret, and the text around it
EXAMPLES = [
    ("GitHub token", "ghp_" + made_up(36), "{}"),
    ("GitHub token", "github_pat_" + made_up(60), "{}"),
    ("Hugging Face token", "hf_" + made_up(34), "{}"),
    ("OpenAI or Anthropic key", "sk-" + made_up(40), "{}"),
    ("Google API key", "AIza" + made_up(35), "{}"),
    ("Google OAuth secret", "GOCSPX-" + made_up(28), "{}"),
    ("AWS access key", "AKIA" + made_up(16).upper(), "{}"),
    ("Slack token", "xoxb-" + made_up(24), "{}"),
    ("JWT", f"eyJ{made_up(20)}.{made_up(30)}.{made_up(30)}", "{}"),
    ("password in a URL", made_up(12), "postgres://admin:{}@db.example.com/app"),
    ("bearer token", made_up(30), "curl -H 'Authorization: Bearer {}'"),
    ("password or key", made_up(12), 'DB_PASSWORD="{}"'),
    ("password or key", made_up(12), "api-key: {}"),
]


@pytest.mark.parametrize(("kind", "secret", "around"), EXAMPLES)
def test_each_kind_is_found_and_removed(kind, secret, around):
    text = "before " + around.format(secret) + " after"
    found_kinds = [name for name, _, _ in find_secrets(text)]
    assert kind in found_kinds
    assert remove_secrets(text) == ("before " + around.format("[removed]") + " after", 1)


def test_a_private_key_is_removed_up_to_its_end_line():
    key = f"-----BEGIN RSA PRIVATE KEY-----\n{made_up(60)}\n{made_up(60)}\n-----END RSA PRIVATE KEY-----"
    assert remove_secrets(f"key:\n{key}\nWhy does it fail?") == ("key:\n[removed]\nWhy does it fail?", 1)


def test_a_private_key_without_an_end_line_is_removed_to_the_end():
    text = f"key:\n-----BEGIN PRIVATE KEY-----\n{made_up(60)}\n{made_up(60)}"
    assert remove_secrets(text) == ("key:\n[removed]", 1)


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer $HF_TOKEN",
        "Authorization: Bearer ${HF_TOKEN_FROM_VAULT}",
        "password=<your-password-1>",
        "password: ********",
        "api_key: xxxxxxxxxxxx",
        "token = process.env.TOKEN_1",
        "secret: {{ vault.secret1 }}",
        "password: [removed]",
        "password: required",
        "postgres://user:$PASSWORD1@host/db",
    ],
)
def test_placeholders_and_ordinary_text_are_not_secrets(text):
    assert find_secrets(text) == []


def test_overlapping_matches_count_once():
    first = "ghp_" + made_up(36)  # matches as a GitHub token and as the value of "token="
    second = "hf_" + made_up(34)
    assert remove_secrets(f"token={first} and {second}") == ("token=[removed] and [removed]", 2)


def test_no_sample_document_has_a_secret(monkeypatch):
    async def describe(image):
        return "an image"

    monkeypatch.setattr(extract, "describe", describe)
    for source in SOURCES:
        folder = DATA_DIR / source
        for change in list_changes(folder, source, {}):
            document = asyncio.run(extract.extract(fetch(folder, change), change))
            assert find_secret_kinds(document) == "", change.path
