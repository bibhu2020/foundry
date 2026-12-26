"""Weeks. The counting for reports follows in step 4."""

from datetime import UTC, datetime


def week_of(time: datetime) -> str:
    """The ISO week in UTC, such as 2026-W51."""
    year, week, _ = time.astimezone(UTC).isocalendar()
    return f"{year}-W{week:02d}"
