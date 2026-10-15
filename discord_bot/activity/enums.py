"""Configuration keys and value enums of the activity cog."""

from enum import StrEnum


class ConfigKey(StrEnum):
    """Configuration keys for the activity cog."""

    TAGS = "tags"
    TRACKED_CHANNELS = "tracked_channels"
    TRACKED_TEXT_CHANNELS = "tracked_text_channels"
    COUNT_MUTED = "count_muted"
    COUNT_OTHER_GAMES = "count_other_games"
    ROLE_RULES = "role_rules"
    ROLE_REMOVAL = "role_removal"


class TagColumn(StrEnum):
    """Column keys of the tags table."""

    TAG = "tag"
    MODE = "mode"


class TagMode(StrEnum):
    """How the role rules of one tag are granted."""

    # Every role whose hours were reached is held at once
    CUMULATIVE = "cumulative"
    # Only the role of the highest step reached is held; lower ones are removed
    LADDER = "ladder"


class TrackedChannelColumn(StrEnum):
    """Column keys of the tracked voice and text channels tables."""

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
