"""Checks and cleaning of texts."""

import re

DASH = r"[\s_\-\u2010-\u2015]*"  # any number of spaces, underscores and dashes
# "CVE-2099-10001", "cve 2099 10001", "CVE_2099_10001", "CVE209910001"
CVE = re.compile(rf"\bCVE{DASH}\d{{4}}{DASH}\d{{4,7}}\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def hide_cve(text: str) -> str:
    """The text without CVE numbers."""
    return CVE.sub("[hidden]", text)


def hide_email(text: str) -> str:
    """The text without email addresses."""
    return EMAIL.sub("[email]", text)


def clean_comment(text: str) -> str:
    """A comment of a user, as it may be saved."""
    return hide_email(hide_cve(text))
