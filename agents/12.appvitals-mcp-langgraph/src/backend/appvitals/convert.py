"""The converters that a collection plan can choose from.

Each takes a value from a source, and raises ValueError if it can't convert it. Guessing would hide a mistake.
Missing values never arrive here.
"""

import math
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from appvitals.checks import hide_email

PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")  # "99.9%"
SEVERITY_NUMBER = re.compile(r"(?:sev\s*)?([0-4])", re.IGNORECASE)  # "Sev2", "sev 2", "2"
SEVERITY_LEVELS = ("critical", "high", "medium", "low")


def is_number(value) -> bool:
    """Whether it is a number. In Python, True and False count as numbers too."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def to_text(value) -> str:
    """12 -> "12". Email addresses are removed."""
    if not isinstance(value, str) and not is_number(value):
        raise ValueError("not a text")
    return hide_email(str(value).strip())


def to_integer(value) -> int:
    """12 or "12" -> 12."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        return int(value)
    if is_number(value) and isinstance(value, int) and value >= 0:
        return value
    raise ValueError("not a whole number")


def to_share(value) -> str:
    """0.999 or "99.9%" -> "0.999". It stays a text, because a float isn't exact."""
    if isinstance(value, str):
        match = PERCENT.fullmatch(value.strip())
        if not match:
            raise ValueError("not a percentage")
        share = Decimal(match[1]) / 100
    elif is_number(value):
        share = Decimal(str(value))
    else:
        raise ValueError("not a number")
    if not 0 <= share <= 1:
        raise ValueError("not between 0 and 1")
    return f"{share:f}"


def to_time_utc(value) -> str:
    """ "2026-12-27T05:30:00+05:30" -> "2026-12-27T00:00:00+00:00"."""
    if not isinstance(value, str):
        raise ValueError("not a time")  # noqa: TRY004 - all converters raise the same error
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError("no time zone")  # a guess could shift a deadline
    return moment.astimezone(UTC).isoformat()


def to_day(value) -> str:
    """ "2026-12-27", checked."""
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("not a day")
    return value


def to_end_of_day(value) -> str:
    """ "2026-12-27" -> "2026-12-28T00:00:00+00:00". From this moment on, the deadline is missed."""
    next_day = date.fromisoformat(to_day(value)) + timedelta(days=1)
    return datetime.combine(next_day, time(), UTC).isoformat()


def to_severity_number(value) -> int:
    """ "Sev2" or 2 -> 2."""
    match = SEVERITY_NUMBER.fullmatch(to_text(value))
    if not match:
        raise ValueError("unknown severity")
    return int(match[1])


def to_severity_level(value) -> str:
    """ "High" -> "high"."""
    level = to_text(value).lower()
    if level == "moderate":
        return "medium"
    if level not in SEVERITY_LEVELS:
        raise ValueError("unknown severity")
    return level


def hours_to_minutes(value) -> int:
    """1.5 -> 90."""
    if not is_number(value) or value < 0:
        raise ValueError("not a number of hours")
    return round(value * 60)


CONVERTERS = {
    "text": to_text,
    "integer": to_integer,
    "share": to_share,
    "time_utc": to_time_utc,
    "day": to_day,
    "end_of_day": to_end_of_day,
    "severity_number": to_severity_number,
    "severity_level": to_severity_level,
    "minutes": to_integer,
    "hours_to_minutes": hours_to_minutes,
}
