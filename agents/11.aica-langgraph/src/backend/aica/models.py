"""Data shapes that several files share, and the shapes that the models fill in.

The model shapes have no limits such as ge=0, because the strict output format may refuse them.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, TypedDict

from pydantic import BaseModel

from aica.catalog import COMPETITORS, INTENT_IDS, PRODUCT_IDS

# --- a conversation ---


@dataclass
class Message:
    """One message, whatever bot it comes from."""

    number: int  # 1, 2, 3 ...
    role: str  # "customer" or "bot"
    text: str
    sent_at: datetime
    cited_pages: list[str]


@dataclass
class Conversation:
    """A conversation in the shape that everything after source.py works with."""

    bot: str  # "ask-microsoft" or "store-assistant"
    id: str
    ended: bool  # marked as ended by the bot
    may_contact: bool  # False if the record doesn't say
    messages: list[Message]


def make_key(bot: str, conversation_id: str) -> str:
    """The key of a conversation. Two bots can use the same ID."""
    return f"{bot}_{conversation_id}"


def ended_at(conversation: Conversation) -> datetime:
    """The time of the last message."""
    return conversation.messages[-1].sent_at


# --- what the models return ---

Outcome = Literal["solved", "partly_solved", "not_solved", "handed_to_person", "no_clear_result"]
Mood = Literal["positive", "neutral", "negative"]
Level = Literal["none", "some", "high"]
Severity = Literal["high", "medium", "low"]
FeedbackType = Literal["complaint", "suggestion"]
Signal = Literal["asks_price", "compares_competitor", "names_quantity", "names_date", "asks_sales_contact"]
Intent = Literal[*INTENT_IDS]
Product = Literal[*PRODUCT_IDS]
# A fixed list, because a free text could contain the customer's own company
Competitor = Literal[*COMPETITORS, "other"]


class Noticed(BaseModel):
    """Personal data that masking has missed."""

    kind: Literal["name", "address", "contact", "number", "other"]
    message: int
    quote: str  # only to recognize false alarms. Never saved, logged or printed


class Evidence(BaseModel):
    """The numbers of the messages behind each label."""

    intent: list[int]
    outcome: list[int]
    mood: list[int]
    declined_or_redirected: list[int]


class Confidence(BaseModel):
    """How sure the model is of each label, from 0 to 1."""

    intent: float
    outcome: float
    mood: float
    declined_or_redirected: float


class Analysis(BaseModel):
    """The answer of the analyze step."""

    personal_data: list[Noticed]
    summary: str
    intent: Intent
    outcome: Outcome
    mood: Mood
    frustration: Level
    wrongly_declined: bool
    wrongly_redirected: bool
    has_feedback: bool
    has_buying_interest: bool
    evidence: Evidence
    confidence: Confidence


class Feedback(BaseModel):
    """One complaint or suggestion."""

    text: str
    product: Product
    type: FeedbackType
    severity: Severity
    messages: list[int]
    confidence: float


class Buying(BaseModel):
    """What shows that the customer wants to buy."""

    signals: list[Signal]
    competitors: list[Competitor]
    product: Product
    company: str
    messages: list[int]
    confidence: float


class Extras(BaseModel):
    """The answer of the find_feedback_and_leads step."""

    feedback: list[Feedback]
    buying: Buying | None


class Claim(BaseModel):
    """Something the bot said that the cited page doesn't support."""

    message: int
    claim: str
    page: str
    confidence: float


class MissingTopic(BaseModel):
    """Something the cited pages should explain, but don't."""

    topic: str
    product: Product
    confidence: float


class PageCheck(BaseModel):
    """The answer of the check_answers step."""

    claims_checked: int
    unsupported: list[Claim]
    missing_topics: list[MissingTopic]


# --- as stored ---


class Labels(TypedDict):
    """The labels of one conversation."""

    summary: str
    intent: str
    outcome: str
    mood: str
    frustration: str
    wrongly_declined: bool
    wrongly_redirected: bool
    evidence: dict
    confidence: dict
    lowest_confidence: float
    feedback: list[dict]
    buying: dict | None  # as Buying, plus the score. Score and company are None without consent
    answers: dict | None  # claims_checked, not_checked, unsupported, missing_topics
