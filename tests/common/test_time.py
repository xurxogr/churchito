"""Tests for the shared datetime helpers."""

from datetime import UTC, datetime, timedelta, timezone

from discord_bot.common.utils.time import ensure_utc


def test_naive_is_reinterpreted_as_utc() -> None:
    """A naive value keeps its wall-clock reading and gains the UTC zone."""
    naive = datetime(2026, 10, 9, 12, 0)

    aware = ensure_utc(naive)

    assert aware == datetime(2026, 10, 9, 12, 0, tzinfo=UTC)


def test_aware_is_returned_unchanged() -> None:
    """An aware value, in any zone, is returned as is."""
    aware = datetime(2026, 10, 9, 12, 0, tzinfo=timezone(timedelta(hours=2)))

    assert ensure_utc(aware) is aware
