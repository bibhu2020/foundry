"""Checks and cleaning of texts."""

import re
from fractions import Fraction

from appvitals.config import MAX_TEXT_CHARS

DASH = r"[\s_\-\u2010-\u2015]*"  # any number of spaces, underscores and dashes
# "CVE-2099-10001", "cve 2099 10001", "CVE_2099_10001", "CVE209910001"
CVE = re.compile(rf"\bCVE{DASH}\d{{4}}{DASH}\d{{4,7}}\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")  # "78", "1,200" or "99.95"
# Phrases of the rules, such as "Sev 2", "30 days" or "60 minutes". Their numbers needn't be in the facts
FIXED = re.compile(
    r"\bsev(?:erity)?[\s-]?[0-4]\b|\b(?:7|seven|30|thirty|90|ninety)[\s-]days?\b"
    r"|\b(?:60|sixty)[\s-]minutes?\b|\bout of 100\b",
    re.IGNORECASE,
)
ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
WORDS = {word: number for number, word in enumerate(ONES + TEENS, start=1)}
WORDS |= {word: 10 * number for number, word in enumerate(TENS, start=2)}
# "twenty", "sixty-one" or "two", but not "one"
WORD = re.compile(
    rf"\b(?:(?:{'|'.join(TENS)})(?:[\s-](?:{'|'.join(ONES)}))?|{'|'.join(ONES[1:] + TEENS)})\b", re.IGNORECASE
)


def hide_cve(text: str) -> str:
    """The text without CVE numbers."""
    return CVE.sub("[hidden]", text)


def hide_email(text: str) -> str:
    """The text without email addresses."""
    return EMAIL.sub("[email]", text)


def clean_comment(text: str) -> str:
    """A comment of a user, as it may be saved."""
    return hide_email(hide_cve(text))


# --- texts of the AI and of reviewers ---


def numbers_in(text: str) -> list[Fraction]:
    """All numbers in digits or words: "1,200 and sixty-one" -> 1200, 61. "one" alone isn't a number here."""
    found = [Fraction(number.replace(",", "")) for number in NUMBER.findall(text)]
    for word in WORD.findall(text):
        tens, _, ones = word.lower().replace(" ", "-").partition("-")
        found.append(Fraction(WORDS[tens] + (WORDS[ones] if ones else 0)))
    return found


def text_problems(text: str, facts: str, phrases: list[str]) -> list[str]:
    """What is wrong with a text. Its numbers must be in the facts, apart from names, dates and fixed phrases."""
    if not text.strip():
        return ["The text is empty."]
    problems = []
    if len(text) > MAX_TEXT_CHARS:
        problems.append("The text is too long.")
    if CVE.search(text):
        problems.append("The text contains a CVE number.")
    if EMAIL.search(text) or LINK.search(text):
        problems.append("The text contains an email address or a link.")

    rest = text
    for phrase in sorted(phrases, key=len, reverse=True):
        rest = re.sub(re.escape(phrase), " ", rest, flags=re.IGNORECASE)
    rest = FIXED.sub(" ", rest)
    allowed = set(numbers_in(facts))
    for number in dict.fromkeys(numbers_in(rest)):
        if number not in allowed:
            problems.append(f"The number {float(number):g} is not in the facts.")
    return problems
