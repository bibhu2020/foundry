"""Replaces personal data with tags such as [PERSON], before a model sees the text or anything is saved."""

import math
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from aica.catalog import KNOWN_NAMES
from aica.clients import Usage, language
from aica.config import LANGUAGE_MAX_CHARS, LANGUAGE_MAX_TEXTS
from aica.models import Conversation, Message

# Applied in this order. A later rule never touches text that an earlier one took.
RULES = [
    ("[EMAIL]", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("[ACCOUNT_OR_ORDER]", r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b"),
    (
        "[IP_ADDRESS]",
        r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])",
    ),
    ("[CARD]", r"(?<![\d-])\d{4}(?:[ -]\d{4}){3}(?![\d-])|(?<![\d-])3\d{3}[ -]\d{6}[ -]\d{5}(?![\d-])"),
    (
        "[PHONE]",
        r"(?<![\w+])\+\d[\d ().-]{6,17}\d(?!\w)|(?<![\w-])\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])",
    ),
    # Letters and digits, such as MS-4471-88213; at least five digits, and not KB5034441, CVE-..., ISO-27001
    (
        "[ACCOUNT_OR_ORDER]",
        r"(?i)\b(?!(?:KB|CVE|ISO|RFC)-?\d)(?=(?:[A-Z-]*\d){5})[A-Z]{2,5}-?\d[\dA-Z]*(?:-[\dA-Z]+)*\b",
    ),
    # Seven or more digits, such as 0098-77123-55; not prices, dates or ranges of years
    (
        "[ACCOUNT_OR_ORDER]",
        (
            r"(?<![\w$€£.,-])"
            r"(?!\d{4}-\d{2}-\d{2}(?!\d))(?!(?:19|20)\d\d-(?:19|20)\d\d(?![\d-]))"
            r"\d(?:-?\d){6,}(?![\w-]|[.,]\d)"
        ),
    ),
]

# What Azure Language finds. The lowest confidence is 0.5 for these
TAGS = {
    "Person": "[PERSON]",
    "Address": "[ADDRESS]",
    "Organization": "[COMPANY]",
    "Email": "[EMAIL]",
    "PhoneNumber": "[PHONE]",
    "IPAddress": "[IP_ADDRESS]",
    "CreditCardNumber": "[CARD]",
}
MASK_TAGS = {tag for tag, _ in RULES} | set(TAGS.values()) | {"[ID_NUMBER]"}  # all that can stand in a text
IGNORED = ("PersonType", "DateTime", "Date", "Quantity", "URL", "Age")

# Names that are also common words. Alone, they aren't replaced: "Will this work?"
COMMON_WORDS = frozenset(
    [
        "will",
        "mark",
        "may",
        "grace",
        "bill",
        "art",
        "rose",
        "hope",
        "joy",
        "frank",
        "dean",
        "chase",
        "grant",
        "drew",
        "rob",
        "sue",
        "pat",
        "jack",
        "april",
        "june",
        "august",
        "summer",
        "faith",
        "max",
        "miles",
        "page",
        "price",
        "young",
        "long",
        "king",
        "white",
        "brown",
        "green",
        "black",
        "case",
        "day",
        "field",
        "hall",
        "hill",
        "lane",
        "rice",
        "wood",
        "stone",
        "cook",
        "baker",
        "power",
        "word",
        "excel",
        "access",
        "teams",
        "azure",
        "the",
        "and",
        "inc",
        "ltd",
        "llc",
        "corp",
        "group",
        "company",
        "store",
        "shop",
        "pharma",
        "toys",
        "tech",
        "systems",
    ]
)


@dataclass
class Span:
    """A piece of a text that is replaced."""

    start: int
    end: int
    tag: str
    text: str


@dataclass
class Masked:
    """The masked messages. `companies` is filled only if the customer may be contacted."""

    messages: list[Message]
    companies: list[str]
    usage: Usage


class MaskingError(Exception):
    """Azure Language couldn't handle a text. What it handled still costs."""

    def __init__(self, usage: Usage):
        super().__init__("A text couldn't be masked")
        self.usage = usage


# --- finding ---


def overlaps(span: Span, others: list[Span]) -> bool:
    """Whether a span shares a character with one of the others."""
    return any(span.start < other.end and other.start < span.end for other in others)


def rule_spans(text: str) -> list[Span]:
    """What our own rules find."""
    spans = []
    for tag, pattern in RULES:
        for match in re.finditer(pattern, text):
            span = Span(match.start(), match.end(), tag, match.group())
            if not overlaps(span, spans):
                spans.append(span)
    return spans


def split_text(text: str) -> list[tuple[int, str]]:
    """Pieces that the service accepts, each with its position in the text."""
    pieces = []
    start = 0
    while len(text) - start > LANGUAGE_MAX_CHARS:
        window = text[start : start + LANGUAGE_MAX_CHARS]
        cut = LANGUAGE_MAX_CHARS
        for separator in (". ", "\n", " "):
            position = window.rfind(separator)
            if position > 0:
                cut = position + len(separator)
                break
        pieces.append((start, window[:cut]))
        start += cut
    pieces.append((start, text[start:]))
    return pieces


def to_span(entity, offset: int) -> Span | None:
    """What the service found, or None if it isn't personal data."""
    if entity.category in IGNORED:
        return None
    tag = TAGS.get(entity.category, "[ID_NUMBER]")
    lowest_confidence = 0.5 if entity.category in TAGS else 0.8
    if entity.confidence_score < lowest_confidence:
        return None
    if tag in ("[PERSON]", "[COMPANY]") and entity.text.lower() in KNOWN_NAMES:
        return None
    start = offset + entity.offset
    return Span(start, start + entity.length, tag, entity.text)


async def ask_language(texts: list[str]) -> tuple[list[list[Span]], Usage]:
    """What Azure Language finds in each text."""
    pieces = []  # (number of the text, position in it, piece)
    for number, text in enumerate(texts):
        if text.strip():  # the service refuses empty texts
            pieces += [(number, offset, piece) for offset, piece in split_text(text)]

    spans = [[] for _ in texts]
    usage = Usage()
    for first in range(0, len(pieces), LANGUAGE_MAX_TEXTS):
        group = pieces[first : first + LANGUAGE_MAX_TEXTS]
        results = await language.recognize_pii_entities([piece for _, _, piece in group], language="en")
        usage.language_records += sum(math.ceil(len(piece) / 1_000) for _, _, piece in group)
        for (number, offset, _), result in zip(group, results, strict=True):
            if result.is_error:
                raise MaskingError(usage)
            for entity in result.entities:
                span = to_span(entity, offset)
                if span:
                    spans[number].append(span)
    return spans, usage


# --- replacing ---


def replace_spans(text: str, spans: list[Span]) -> str:
    """Replace from the end to the start, so that the positions stay right."""
    for span in sorted(spans, key=lambda span: span.start, reverse=True):
        text = text[: span.start] + span.tag + text[span.end :]
    return text


def name_words(name: str) -> list[str]:
    """The parts of a name that identify somebody: no initials, and no common words."""
    words = [word for word in re.split(r"[\s,]+", name) if len(word) >= 2]
    return [word for word in words if word.lower() not in COMMON_WORDS]


def replace_name(text: str, name: str, tag: str) -> str:
    """Replace a name and its single parts, whole words only: Dana, but not Danaher."""
    if re.search(r"[\s,]", name.strip()):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", tag, text, flags=re.IGNORECASE)
    for word in name_words(name):
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", tag, text)  # only with the same capital letters
    return text


async def mask(conversation: Conversation) -> Masked:
    """Replace the personal data in all messages. Company names stay if the customer may be contacted."""
    texts = [message.text for message in conversation.messages]
    found, usage = await ask_language(texts)

    names = set()
    companies = set()
    masked_texts = []
    for text, language_spans in zip(texts, found, strict=True):
        spans = rule_spans(text)
        for span in language_spans:
            if overlaps(span, spans):
                continue
            if span.tag == "[PERSON]":
                names.add(span.text)
            if span.tag == "[COMPANY]":
                companies.add(span.text)
                if conversation.may_contact:
                    continue
            spans.append(span)
        masked_texts.append(replace_spans(text, spans))

    # A name found in one message is replaced in all of them. The longest first: Dana Whitfield, then Dana
    replacements = [(name, "[PERSON]") for name in sorted(names, key=len, reverse=True)]
    if not conversation.may_contact:
        replacements += [(name, "[COMPANY]") for name in sorted(companies, key=len, reverse=True)]
        companies = set()
    messages = []
    for message, text in zip(conversation.messages, masked_texts, strict=True):
        for name, tag in replacements:
            text = replace_name(text, name, tag)
        messages.append(replace(message, text=text))
    return Masked(messages, sorted(companies), usage)


async def mask_text(text: str) -> str:
    """Replace the personal data in a single text, company names included."""
    message = Message(number=1, role="customer", text=text, sent_at=datetime.now(UTC), cited_pages=[])
    masked = await mask(Conversation("", "", True, False, [message]))
    return masked.messages[0].text
