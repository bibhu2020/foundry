"""Made-up records for the tests of figures, reports and the API."""

LABELS = {
    "summary": "The customer asked for a price.",
    "intent": "pricing",
    "outcome": "solved",
    "mood": "neutral",
    "frustration": "none",
    "wrongly_declined": False,
    "wrongly_redirected": False,
    "evidence": {"intent": [1]},
    "confidence": {"intent": 0.5},
    "lowest_confidence": 0.5,
    "feedback": [],
    "buying": None,
    "answers": None,
}


def make_record(id="c-1", bot="ask-microsoft", status="counted", week="2026-W51", **labels):
    """A stored record. Only results that count, or that wait for a review, have labels."""
    return {
        "conversation_key": f"{bot}_{id}",
        "bot": bot,
        "conversation_id": id,
        "status": status,
        "reason": "low_confidence" if status == "review" else "",
        "hash": "h1",
        "ended_at": "2026-12-16T10:00:00+00:00",
        "week": week,
        "may_contact": False,
        "attempts": 0,
        "labels": LABELS | labels if status in ("counted", "review") else None,
        "reviewed_by": None,
        "reviewed_at": None,
    }
