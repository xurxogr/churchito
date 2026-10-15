"""Tests for the pure text tracking decisions."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import discord
import pytest

from discord_bot.activity import text, tracking
from discord_bot.activity.enums import ConfigKey

NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
COOLDOWN = timedelta(minutes=5)


def message(**overrides: Any) -> MagicMock:
    """Message mock from a member in a guild, overridable per test."""
    msg = MagicMock(spec=discord.Message)
    msg.guild = MagicMock()
    msg.author = MagicMock(bot=False)
    msg.webhook_id = None
    msg.type = discord.MessageType.default
    for key, value in overrides.items():
        setattr(msg, key, value)
    return msg


@pytest.mark.parametrize(
    ("overrides", "counts"),
    [
        ({}, True),
        ({"type": discord.MessageType.reply}, True),
        ({"guild": None}, False),
        ({"author": MagicMock(bot=True)}, False),
        ({"webhook_id": 123}, False),
        ({"type": discord.MessageType.pins_add}, False),
    ],
)
def test_counts_as_activity(overrides: dict[str, Any], counts: bool) -> None:
    """Only members' ordinary messages and replies in a guild count."""
    assert text.counts_as_activity(message(**overrides)) is counts


def test_tracked_channel_id_uses_the_parent_of_threads() -> None:
    """A thread counts as the channel it hangs from."""
    thread = MagicMock(spec=discord.Thread, parent_id=10)
    channel = MagicMock(spec=discord.TextChannel, id=20)

    assert text.tracked_channel_id(thread) == 10
    assert text.tracked_channel_id(channel) == 20
    assert text.tracked_channel_id(object()) is None


def test_tags_due_respects_cooldown_and_voice() -> None:
    """A tag pays once per cooldown and never while the member counts it in voice."""
    last = {"front": NOW - timedelta(minutes=4), "logi": NOW - COOLDOWN}

    due = text.tags_due(
        tags=frozenset({"front", "logi", "chat", "war"}),
        last_credits=last,
        voice_tags=frozenset({"war"}),
        now=NOW,
        cooldown=COOLDOWN,
    )

    assert due == {"logi", "chat"}


def test_text_table_is_read_with_the_same_rules_as_voice() -> None:
    """The text table keeps only defined tags and collects repeated channels."""
    config = {
        "tags": [{"tag": "chat", "mode": "cumulative"}, {"tag": "front", "mode": "cumulative"}],
        "tracked_text_channels": [
            {"channel": 1, "tag": "chat"},
            {"channel": 1, "tag": "Front"},
            {"channel": 2, "tag": "undefined"},
        ],
    }

    assert tracking.tracked_tags(config, ConfigKey.TRACKED_TEXT_CHANNELS) == {
        1: frozenset({"chat", "front"})
    }
    assert tracking.tracked_tags(config) == {}
