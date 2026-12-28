"""Reads the score rules."""

from fractions import Fraction

import yaml

from appvitals.config import DATA_DIR

RULES_FILE = DATA_DIR / "rules.yaml"


def load_rules() -> dict:
    """The rules as a dictionary."""
    return exact(yaml.safe_load(RULES_FILE.read_text(encoding="utf-8")))


def exact(value):
    """The same, but with fractions instead of numbers with a decimal point. Those would add small errors."""
    if isinstance(value, dict):
        return {key: exact(item) for key, item in value.items()}
    if isinstance(value, float):
        return Fraction(str(value))
    return value
