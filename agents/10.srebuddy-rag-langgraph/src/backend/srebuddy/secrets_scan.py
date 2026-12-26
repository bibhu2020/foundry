"""Finds and removes passwords, keys and tokens.

Limit: a password made only of letters, such as "password: correcthorse", isn't found.
"""

import re

# The format alone is proof
KNOWN = {
    # From the BEGIN line to the END line, or to the end of the text if there is no END line
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?s:.*?)(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})",
    "Hugging Face token": r"\bhf_[A-Za-z0-9]{30,}",
    "OpenAI or Anthropic key": r"\bsk-[A-Za-z0-9_-]{20,}",
    "Google API key": r"\bAIza[A-Za-z0-9_-]{35}",
    "Google OAuth secret": r"\bGOCSPX-[A-Za-z0-9_-]{20,}",
    "AWS access key": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Slack token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "JWT": r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
}

# A secret only if the value isn't a placeholder
VALUE = {
    # postgres://user:VALUE@host
    "password in a URL": r"[a-z][a-z0-9+.-]*://[^\s/:@]+:(?P<value>[^\s/@]+)@",
    # Authorization: Bearer VALUE
    "bearer token": r"(?i)\bbearer\s+(?P<value>[^\s\"'`,;]{16,})",
    # DB_PASSWORD="VALUE" or api-key: VALUE
    "password or key": r"(?i)(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|account[_-]?key|enc[_-]?key)"
    r"[\"']?\s*[:=]\s*[\"']?(?P<value>[^\s\"'`,;|]{8,})",
}

# $HF_TOKEN, %TOKEN%, <password>, {{ token }}, ***, xxxx, [removed], process.env.TOKEN, os.environ["TOKEN"]
PLACEHOLDER = r"(?i)^(?:\$|%|<|\{\{|\*{3}|x{4,}$|\[removed\]|process\.env|os\.environ)"


def find_secrets(text: str) -> list[tuple[str, int, int]]:
    """The kind, start and end of each secret in the text."""
    secrets = []
    for name, pattern in KNOWN.items():
        for match in re.finditer(pattern, text):
            secrets.append((name, match.start(), match.end()))
    for name, pattern in VALUE.items():
        for match in re.finditer(pattern, text):
            if is_secret_value(name, match["value"]):
                secrets.append((name, match.start("value"), match.end("value")))
    return secrets


def is_secret_value(name: str, value: str) -> bool:
    """Whether a value found by one of the VALUE patterns is a real secret."""
    if re.search(PLACEHOLDER, value):
        return False
    if name == "password or key":
        # Ordinary sentences such as "password: required" must not match
        has_letter = re.search(r"[A-Za-z]", value)
        has_digit = re.search(r"\d", value)
        return bool(has_letter and has_digit)
    return True


def remove_secrets(text: str) -> tuple[str, int]:
    """The text with each secret replaced by "[removed]", and how many there were."""
    positions = sorted((start, end) for _, start, end in find_secrets(text))

    merged = []
    for start, end in positions:
        if merged and start < merged[-1][1]:  # overlaps the one before
            previous_start, previous_end = merged.pop()
            merged.append((previous_start, max(previous_end, end)))
        else:
            merged.append((start, end))

    for start, end in reversed(merged):  # from the end, so that the other positions stay right
        text = text[:start] + "[removed]" + text[end:]
    return text, len(merged)
