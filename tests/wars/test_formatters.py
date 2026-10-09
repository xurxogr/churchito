"""Tests for the wars formatters and event payloads."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from discord_bot.wars.config import WAR_PLACEHOLDERS
from discord_bot.wars.events import war_event_payload
from discord_bot.wars.formatters import build_war_context, format_duration, format_message
from discord_bot.wars.models import War

NOW = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)


class TestFormatMessage:
    """Template placeholders are replaced textually."""

    def test_replaces_known_placeholders(self) -> None:
        """Values are inserted and None becomes empty."""
        assert format_message("{a}-{b}-{c}", a="x", b=None, c=3) == "x--3"

    def test_leaves_unknown_placeholders(self) -> None:
        """Unknown tokens stay as typed."""
        assert format_message("{a} {zzz}", a="x") == "x {zzz}"

    def test_empty_template_gives_empty_string(self) -> None:
        """A missing template renders nothing."""
        assert format_message(None, a="x") == ""
        assert format_message("", a="x") == ""


class TestFormatDuration:
    """Durations read as compact day/hour/minute strings."""

    @pytest.mark.parametrize(
        ("duration", "expected"),
        [
            (timedelta(seconds=30), "<1m"),
            (timedelta(minutes=12), "12m"),
            (timedelta(hours=2), "2h"),
            (timedelta(hours=2, minutes=5), "2h 5m"),
            (timedelta(days=3, hours=4, minutes=12), "3d 4h 12m"),
            (timedelta(days=1), "1d"),
            (timedelta(seconds=-100), "<1m"),
        ],
    )
    def test_formats(self, duration: timedelta, expected: str) -> None:
        """Each span renders as expected."""
        assert format_duration(duration) == expected


def _guild(member_names: dict[int, str] | None = None) -> MagicMock:
    """Build a guild mock resolving the given member IDs to display names."""
    names = member_names or {}
    guild = MagicMock()

    def get_member(user_id: int) -> MagicMock | None:
        if user_id not in names:
            return None
        member = MagicMock()
        member.display_name = names[user_id]
        return member

    guild.get_member.side_effect = get_member
    return guild


class TestBuildWarContext:
    """The context fills every placeholder the schema advertises."""

    def test_active_war_context(self) -> None:
        """An active war has no end data and a running duration."""
        war = War(
            id=1,
            guild_id=1,
            name="War 120",
            number=120,
            faction="Colonial",
            started_by=10,
            started_at=NOW - timedelta(hours=6),
        )

        context = build_war_context(war=war, guild=_guild({10: "Alice"}), now=NOW)

        assert set(context) == set(WAR_PLACEHOLDERS)
        assert context["name"] == "War 120"
        assert context["number"] == 120
        assert context["status"] == "Active"
        assert context["result"] == "Unknown"
        assert context["duration"] == "6h"
        assert context["started_by"] == "Alice"
        assert context["started_by_mention"] == "<@10>"
        assert context["started_at"] == "2026-10-09 06:00"
        assert context["started_at_relative"].startswith("<t:")
        assert context["ended_by"] is None
        assert context["ended_by_mention"] is None
        assert context["ended_at"] is None
        assert context["ended_at_relative"] is None

    def test_ended_war_context(self) -> None:
        """An ended war reports the result and who ended it; unknown members are labelled."""
        war = War(
            id=1,
            guild_id=1,
            name="War 120",
            faction="Colonial",
            winner_faction="Warden",
            started_by=10,
            started_at=NOW - timedelta(days=2),
            ended_by=20,
            ended_at=NOW - timedelta(days=1),
        )

        context = build_war_context(war=war, guild=_guild(), now=NOW)

        assert context["status"] == "Ended"
        assert context["result"] == "Defeat"
        assert context["duration"] == "1d"
        assert context["started_by"] == "Unknown(10)"
        assert context["ended_by"] == "Unknown(20)"
        assert context["ended_by_mention"] == "<@20>"
        assert context["ended_at"] == "2026-10-08 12:00"
        assert context["winner_faction"] == "Warden"


def test_event_payload_is_plain_data() -> None:
    """Subscribers get scalar fields, not the ORM object."""
    started_at = NOW - timedelta(days=1)
    war = War(id=5, guild_id=1, name="War 120", started_by=10, started_at=started_at)

    payload = war_event_payload(war)

    assert payload == {
        "war_id": 5,
        "guild_id": 1,
        "name": "War 120",
        "number": None,
        "faction": None,
        "winner_faction": None,
        "started_by": 10,
        "started_at": started_at,
        "ended_by": None,
        "ended_at": None,
    }
