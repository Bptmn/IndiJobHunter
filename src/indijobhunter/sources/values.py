"""Values as sites answer them, read the same way by every source that meets them: a text that may
be blank, a JSON number, an ISO date that may lack its time zone, and the keywords of a search."""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any


def clean_text(value: Any) -> str | None:
    """A string the site answered, stripped; None when it is blank or not a string."""
    return value.strip() or None if isinstance(value, str) else None


def json_number(value: Any) -> float | None:
    """A JSON number as a float; None for anything else, a boolean included (a JSON `true` is an
    `int` in Python)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def iso_datetime(value: str) -> datetime:
    """An ISO 8601 date and time ("2026-10-21T15:30:00Z"), in UTC when it states no time zone."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def searched_keywords(keywords: Iterable[str]) -> list[str]:
    """The keywords a source searches: stripped, the blank ones left out."""
    return [stripped for keyword in keywords if (stripped := keyword.strip())]
