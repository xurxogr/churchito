"""Tests for the war date argument parser."""

from datetime import UTC, datetime

import pytest

from discord_bot.wars.dates import parse_war_date


class TestParseWarDate:
    """Accepted and rejected date texts."""

    def test_bare_date_is_utc_midnight(self) -> None:
        """A date without time means 00:00 UTC."""
        assert parse_war_date("2026-10-01") == datetime(2026, 10, 1, tzinfo=UTC)

    def test_date_with_time(self) -> None:
        """Hours and minutes are read when given."""
        assert parse_war_date(" 2026-10-01 18:30 ") == datetime(2026, 10, 1, 18, 30, tzinfo=UTC)

    @pytest.mark.parametrize(
        "text",
        ["", "yesterday", "01/10/2026", "2026-10-01T18:30", "2026-13-01", "2026-10-01 25:00"],
    )
    def test_rejects_other_formats(self, text: str) -> None:
        """Anything else is a ValueError naming the expected formats."""
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            parse_war_date(text)
