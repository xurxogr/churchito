"""Configuration schema for the activity cog."""

from discord_bot.activity.enums import (
    ConfigKey,
    RoleRemoval,
    RoleRuleColumn,
    TagColumn,
    TagMode,
    TrackedChannelColumn,
)
from discord_bot.activity.models import TAG_MAX_LENGTH
from discord_bot.activity.validation import (
    CROSS_CHECKED_KEYS,
    validate_role_rules,
    validate_tag_references,
    validate_tags,
    validate_tracked_channels,
)
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.schemas.config_option import ConfigOption

COG_NAME = "activity"

# Open sessions are persisted this often so hours show up without waiting
# for the member to leave, and a crash loses at most this much
FLUSH_INTERVAL_MINUTES = 15
# A message in a tracked text channel is worth this many minutes, and a member
# earns it at most once per tag in this many minutes
TEXT_CREDIT_MINUTES = 5

# Tag pickers offer the tags defined in the tags table
TAG_REFERENCE = {"option": ConfigKey.TAGS, "column": TagColumn.TAG}


ACTIVITY_CONFIG_SCHEMA = CogConfigSchema(
    cog_name=COG_NAME,
    display_name="Activity",
    description="Count the time members spend in voice channels during the active war",
    icon="🎙️",
    config_validator=validate_tag_references,
    config_validator_keys=CROSS_CHECKED_KEYS,
    options=[
        # ===== 1. TRACKING =====
        ConfigOption(
            key=ConfigKey.TAGS,
            name="Tags",
            description=(
                "Tags that voice time is counted under (for example 'front' and "
                "'logistics'). Channels and role rules pick one of these. Cumulative: a "
                "member keeps every role of the tag whose hours they reached. Ladder: a "
                "member keeps only the role of the highest step reached and the lower "
                "ones are removed."
            ),
            option_type=ConfigOptionType.TABLE,
            default=[],
            columns=[
                {
                    "key": TagColumn.TAG,
                    "name": "Tag",
                    "type": "string",
                    "required": True,
                    "max_length": TAG_MAX_LENGTH,
                },
                {
                    "key": TagColumn.MODE,
                    "name": "Roles",
                    "type": "choice",
                    "required": True,
                    "choices": [
                        ["Cumulative (keep every role reached)", TagMode.CUMULATIVE],
                        ["Ladder (keep only the highest role)", TagMode.LADDER],
                    ],
                },
            ],
            custom_validator=validate_tags,
            group="Tracking",
        ),
        ConfigOption(
            key=ConfigKey.TRACKED_CHANNELS,
            name="Tracked voice channels",
            description=(
                "Voice channels or categories whose presence counts, each under one of "
                "the tags. A category counts every voice channel under it, including "
                "those created later. Repeat a channel or category in another row to "
                "count it under several tags; a channel also counts under its "
                "category's tags. Channels not listed do not count."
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
                    "type": "table_ref",
                    "source": TAG_REFERENCE,
                    "required": True,
                },
            ],
            custom_validator=validate_tracked_channels,
            group="Tracking",
        ),
        ConfigOption(
            key=ConfigKey.TRACKED_TEXT_CHANNELS,
            name="Tracked text channels",
            description=(
                "Text channels where writing counts, each under one of the tags. A "
                f"message is worth {TEXT_CREDIT_MINUTES} minutes and counts at most once "
                f"every {TEXT_CREDIT_MINUTES} minutes per member and tag; threads count "
                "as their channel. A member already counting in voice under the same tag "
                "earns nothing extra. Repeat a channel in another row to count it under "
                "several tags."
            ),
            option_type=ConfigOptionType.TABLE,
            default=[],
            columns=[
                {
                    "key": TrackedChannelColumn.CHANNEL,
                    "name": "Text channel",
                    "type": "channel",
                    "required": True,
                },
                {
                    "key": TrackedChannelColumn.TAG,
                    "name": "Tag",
                    "type": "table_ref",
                    "source": TAG_REFERENCE,
                    "required": True,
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
                "war, counting only the time spent under the rule's tag. How several "
                "roles of one tag combine is set in the tags table. Rules are checked "
                f"every {FLUSH_INTERVAL_MINUTES} minutes."
            ),
            option_type=ConfigOptionType.TABLE,
            default=[],
            columns=[
                {
                    "key": RoleRuleColumn.TAG,
                    "name": "Tag",
                    "type": "table_ref",
                    "source": TAG_REFERENCE,
                    "required": True,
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
