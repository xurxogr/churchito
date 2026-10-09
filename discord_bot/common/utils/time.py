"""Datetime helpers shared by the cogs."""

from datetime import UTC, datetime


def ensure_utc(dt: datetime) -> datetime:
    """Make a datetime timezone-aware, treating naive values as UTC.

    SQLite returns naive datetimes even for ``DateTime(timezone=True)``
    columns, and every value this bot stores is UTC, so a naive value read
    back from the database is reinterpreted as UTC instead of local time.

    Args:
        dt (datetime): Naive (UTC) or timezone-aware datetime

    Returns:
        datetime: The same instant, always timezone-aware
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt
