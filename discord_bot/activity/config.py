"""Configuration and schema for the activity cog."""

from enum import StrEnum
from typing import Any

from discord_bot.activity.models import TAG_MAX_LENGTH
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game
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
    COUNT_OTHER_GAMES = "count_other_games"
    ROLE_RULES = "role_rules"
    ROLE_REMOVAL = "role_removal"


class TrackedChannelColumn(StrEnum):
    """Column keys of the tracked channels table."""

    CHANNEL = "channel"
    TAG = "tag"


class RoleRuleColumn(StrEnum):
    """Column keys of the activity role rules table."""

    TAG = "tag"
    MIN_HOURS = "min_hours"
    ROLE = "role"


class RoleRemoval(StrEnum):
    """When the roles granted by the rules are taken back."""

    NEVER = "never"
    WAR_END = "war_end"
    WAR_START = "war_start"


MIN_HOURS_LOWER_BOUND = 1


def validate_tracked_channels(value: Any) -> str | None:
    """Reject a tracked channels table that lists the same channel or category twice.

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
            return f"Row {index}: the channel or category is already in the table"
        seen.add(channel)
    return None


def validate_role_rules(value: Any) -> str | None:
    """Reject rules without a positive hour threshold or repeated for the same tag and role.

    Args:
        value (Any): Table rows as submitted

    Returns:
        str | None: Error message, or None when the rows are consistent
    """
    seen: set[tuple[str, Any]] = set()
    for index, row in enumerate(value, start=1):
        hours = row.get(RoleRuleColumn.MIN_HOURS)
        if not isinstance(hours, int) or isinstance(hours, bool) or hours < MIN_HOURS_LOWER_BOUND:
            return f"Row {index}: the minimum hours must be a whole number of at least 1"
        tag = str(row.get(RoleRuleColumn.TAG) or "").strip().lower()
        key = (tag, row.get(RoleRuleColumn.ROLE))
        if key in seen:
            return f"Row {index}: there is already a rule for this tag and role"
        seen.add(key)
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
                "Voice channels or categories whose presence counts, each with a tag (for "
                "example 'front' and 'logistics'). A category counts every voice channel "
                "under it, including those created later; a channel listed on its own "
                "keeps its tag over its category's. Time is stored per tag, so later rules "
                "can require hours of one tag only. Channels not listed do not count."
            ),
            option_type=ConfigOptionType.TABLE,
            default=[],
            columns=[
                {
                    "key": TrackedChannelColumn.CHANNEL,
                    "name": "Voice channel or category",
                    "type": "voice_channel_or_category",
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
        ConfigOption(
            key=ConfigKey.COUNT_OTHER_GAMES,
            name="Count members playing another game",
            description=(
                "Keep counting a member whose Discord activity shows they are playing a "
                "game other than the server's. When off, the count pauses while they "
                "play something else and resumes when they switch back or stop. Members "
                "who show no game, or hide their activity, always count."
            ),
            option_type=ConfigOptionType.BOOLEAN,
            default=False,
            games=frozenset({Game.FOXHOLE, Game.ANVIL}),
            group="Tracking",
        ),
        # ===== 2. ACTIVITY ROLES =====
        ConfigOption(
            key=ConfigKey.ROLE_RULES,
            name="Activity role rules",
            description=(
                "Grant a role to members who reach a number of voice hours in the active "
                "war. Leave the tag empty to count every tracked channel, or set one to "
                "count only the channels with that tag. Rules are checked every "
                f"{FLUSH_INTERVAL_MINUTES} minutes."
            ),
            option_type=ConfigOptionType.TABLE,
            default=[],
            columns=[
                {
                    "key": RoleRuleColumn.TAG,
                    "name": "Tag",
                    "type": "string",
                    "required": False,
                    "max_length": TAG_MAX_LENGTH,
                },
                {
                    "key": RoleRuleColumn.MIN_HOURS,
                    "name": "Minimum hours",
                    "type": "integer",
                    "required": True,
                },
                {
                    "key": RoleRuleColumn.ROLE,
                    "name": "Role to grant",
                    "type": "role",
                    "required": True,
                    "manageable_only": True,
                    "allow_duplicates": True,
                },
            ],
            custom_validator=validate_role_rules,
            group="Activity roles",
        ),
        ConfigOption(
            key=ConfigKey.ROLE_REMOVAL,
            name="Take the roles back",
            description=(
                "When the roles granted by the rules are removed from everyone who holds "
                "them: never, when the war ends, or when the next war starts (so members "
                "keep the role between wars)."
            ),
            option_type=ConfigOptionType.TEXT_CHOICE,
            choices=[
                ("Never", RoleRemoval.NEVER),
                ("When the war ends", RoleRemoval.WAR_END),
                ("When the next war starts", RoleRemoval.WAR_START),
            ],
            default=RoleRemoval.WAR_START,
            group="Activity roles",
        ),
    ],
)
