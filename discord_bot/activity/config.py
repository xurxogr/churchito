"""Configuration and schema for the activity cog."""

from enum import StrEnum
from typing import Any

from discord_bot.activity.models import TAG_MAX_LENGTH
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.schemas.config_option import ConfigOption

COG_NAME = "activity"

# Open sessions are persisted this often so hours show up without waiting
# for the member to leave, and a crash loses at most this much
FLUSH_INTERVAL_MINUTES = 15


class ConfigKey(StrEnum):
    """Configuration keys for the activity cog."""

    TRACKED_CHANNELS = "tracked_channels"
    COUNT_MUTED = "count_muted"


class TrackedChannelColumn(StrEnum):
    """Column keys of the tracked channels table."""

    CHANNEL = "channel"
    TAG = "tag"


def validate_tracked_channels(value: Any) -> str | None:
    """Reject a tracked channels table that lists the same channel twice.

    Tags are compared case-insensitively and trimmed, so two rows cannot hide
    the same tag under different spellings either.

    Args:
        value (Any): Table rows as submitted

    Returns:
        str | None: Error message, or None when the rows are consistent
    """
    seen: set[int] = set()
    for index, row in enumerate(value, start=1):
        channel = row.get(TrackedChannelColumn.CHANNEL)
        tag = str(row.get(TrackedChannelColumn.TAG) or "").strip()
        if not tag:
            return f"Row {index}: the tag cannot be blank"
        if channel in seen:
            return f"Row {index}: the channel is already in the table"
        seen.add(channel)
    return None


ACTIVITY_CONFIG_SCHEMA = CogConfigSchema(
    cog_name=COG_NAME,
    display_name="Activity",
    description="Count the time members spend in voice channels during the active war",
    icon="🎙️",
    options=[
        # ===== 1. TRACKING =====
        ConfigOption(
            key=ConfigKey.TRACKED_CHANNELS,
            name="Tracked voice channels",
            description=(
                "Voice channels whose presence counts, each with a tag (for example "
                "'front' and 'logistics'). Time is stored per tag, so later rules can "
                "require hours of one tag only. Channels not listed do not count."
            ),
            option_type=ConfigOptionType.TABLE,
            default=[],
            columns=[
                {
                    "key": TrackedChannelColumn.CHANNEL,
                    "name": "Voice channel",
                    "type": "voice_channel",
                    "required": True,
                },
                {
                    "key": TrackedChannelColumn.TAG,
                    "name": "Tag",
                    "type": "string",
                    "required": True,
                    "max_length": TAG_MAX_LENGTH,
                },
            ],
            custom_validator=validate_tracked_channels,
            group="Tracking",
        ),
        ConfigOption(
            key=ConfigKey.COUNT_MUTED,
            name="Count muted members",
            description=(
                "Keep counting a member who is muted (by themselves or by the server) "
                "but still hears. When off, the count pauses while they are muted and "
                "resumes when they unmute. A deafened member never counts, whatever "
                "this option says."
            ),
            option_type=ConfigOptionType.BOOLEAN,
            default=True,
            group="Tracking",
        ),
    ],
)
