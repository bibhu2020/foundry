"""Each converter with right and wrong values."""

import pytest
from appvitals.convert import CONVERTERS

RIGHT = [
    ("text", " Title ", "Title"),
    ("text", 12, "12"),
    ("text", "Ask a@b.example", "Ask [email]"),
    ("integer", 12, 12),
    ("integer", "12", 12),
    ("integer", 0, 0),
    ("share", 0.999, "0.999"),
    ("share", "99.9%", "0.999"),
    ("share", "99.95 %", "0.9995"),
    ("share", "100%", "1"),
    ("share", 1, "1"),
    ("time_utc", "2026-12-27T05:30:00+05:30", "2026-12-27T00:00:00+00:00"),
    ("time_utc", "2026-12-27T00:00:00Z", "2026-12-27T00:00:00+00:00"),
    ("time_utc", "2026-12-27T02:00:00+05:30", "2026-12-26T20:30:00+00:00"),
    ("day", "2026-12-27", "2026-12-27"),
    ("end_of_day", "2026-12-27", "2026-12-28T00:00:00+00:00"),
    ("end_of_day", "2026-12-31", "2027-01-01T00:00:00+00:00"),
    ("severity_number", "Sev2", 2),
    ("severity_number", "sev 2", 2),
    ("severity_number", 2, 2),
    ("severity_number", "0", 0),
    ("severity_level", "High", "high"),
    ("severity_level", "CRITICAL", "critical"),
    ("severity_level", "moderate", "medium"),
    ("minutes", 90, 90),
    ("hours_to_minutes", 1.5, 90),
    ("hours_to_minutes", 0.33, 20),
]
WRONG = [
    ("text", ["a"]),
    ("text", True),
    ("integer", True),
    ("integer", -1),
    ("integer", "-1"),
    ("integer", 1.5),
    ("integer", "a few"),
    ("share", "99.9"),  # percent or not?
    ("share", 99.9),
    ("share", "101%"),
    ("share", -0.1),
    ("share", True),
    ("share", float("nan")),
    ("time_utc", "2026-12-27T00:00:00"),  # no time zone
    ("time_utc", "2026-12-27"),
    ("time_utc", "yesterday"),
    ("time_utc", 1766793600),
    ("day", "2026-02-30"),
    ("day", "27.12.2026"),
    ("day", "20261227"),
    ("day", "2026-12-27T00:00:00Z"),
    ("end_of_day", "soon"),
    ("severity_number", "Sev5"),
    ("severity_number", "High"),
    ("severity_number", 12),
    ("severity_number", True),
    ("severity_level", "Urgent"),
    ("severity_level", 1),
    ("minutes", -5),
    ("hours_to_minutes", -1),
    ("hours_to_minutes", "1.5"),
    ("hours_to_minutes", float("inf")),
]


@pytest.mark.parametrize(("name", "value", "expected"), RIGHT)
def test_right(name, value, expected):
    result = CONVERTERS[name](value)
    assert result == expected
    assert type(result) is type(expected)


@pytest.mark.parametrize(("name", "value"), WRONG)
def test_wrong(name, value):
    with pytest.raises(ValueError):
        CONVERTERS[name](value)


def test_every_converter_is_tested():
    assert {name for name, *_ in RIGHT} == {name for name, _ in WRONG} == set(CONVERTERS)
