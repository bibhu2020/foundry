"""The rules can't change without a new version."""

import json
from fractions import Fraction
from pathlib import Path

from appvitals.plans import fingerprint
from appvitals.rules import RULES_FILE, load_rules


def test_new_version_for_each_change():
    versions = json.loads((Path(__file__).parent / "rules_versions.json").read_text())
    version = str(load_rules()["version"])
    message = "data/rules.yaml has changed. Raise its version, and add the new hash to tests/rules_versions.json"
    assert versions.get(version) == fingerprint(RULES_FILE), message


def test_exact_numbers():
    assert load_rules()["web"]["low"] == Fraction(1, 2)
