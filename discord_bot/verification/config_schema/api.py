"""Verification API options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.faction import Faction
from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.config_schema.placeholders import SHARD_PLACEHOLDER_GAMES
from discord_bot.verification.enums import AutoProcessMode, ConfigKey, NameMatchMode

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.VERIFICATION_FACTION,
        name="Required faction",
        description="Faction that users must have to pass verification",
        option_type=ConfigOptionType.TEXT_CHOICE,
        # Every faction is a valid stored value; the dashboard offers the game's own
        choices=[(faction.value, faction.api_value) for faction in Faction],
        choices_by_game={
            game: [(faction.value, faction.api_value) for faction in Faction.for_game(game)]
            for game in Game
        },
        default="",
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_SHARD,
        name="Required shard",
        description=(
            "Shard that users must have to pass verification (Foxhole only; empty skips the check)"
        ),
        option_type=ConfigOptionType.TEXT_CHOICE,
        # Foxhole runs a single shard nowadays; empty means no shard check
        choices=[("LIVE", "LIVE")],
        default="",
        games=frozenset({Game.FOXHOLE}),
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_TIME_DIFF,
        name="Maximum time difference (days)",
        description=("Maximum difference between game time and current time (0 to disable)"),
        option_type=ConfigOptionType.INTEGER,
        default=0,
        min_value=0,
        max_value=999,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_AUTOMATIC,
        name="Automatic processing",
        description="Approve/reject automatically based on configured rules",
        option_type=ConfigOptionType.TEXT_CHOICE,
        choices=[
            ("None", AutoProcessMode.NONE),
            ("Rejections only", AutoProcessMode.REJECT_ONLY),
            ("Approvals only", AutoProcessMode.APPROVE_ONLY),
            ("Both", AutoProcessMode.BOTH),
        ],
        default=AutoProcessMode.NONE,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_INVALID_SCREENSHOTS,
        name="Auto-reject: Invalid screenshots",
        description="Automatically reject when screenshots are unreadable or invalid",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_NAME_MISMATCH,
        name="Auto-reject: Name mismatch",
        description="Automatically reject when game name doesn't match Discord name",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_HAS_REGIMENT,
        name="Auto-reject: Wrong regiment",
        description="Automatically reject when user has a regiment (or wrong regiment)",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_TIME_DIFF,
        name="Auto-reject: Old screenshot",
        description="Automatically reject when screenshot is too old",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_WRONG_SHARD,
        name="Auto-reject: Wrong shard",
        description="Automatically reject when shard doesn't match the required one",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        games=frozenset({Game.FOXHOLE}),
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_WRONG_FACTION,
        name="Auto-reject: Wrong faction",
        description="Automatically reject when faction doesn't match the required one",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_MATCH_NAME,
        name="Verify name",
        description="Comparison mode between Discord name and game name",
        option_type=ConfigOptionType.TEXT_CHOICE,
        choices=[
            ("Do not check", NameMatchMode.NONE),
            ("Exact", NameMatchMode.EXACT),
            ("Must contain", NameMatchMode.CONTAINS),
            ("Letters only (a-z)", NameMatchMode.ALPHA_ONLY),
        ],
        default=NameMatchMode.NONE,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_VALID_REGIMENT,
        name="Valid regiment",
        description=(
            "ID of the regiment allowed for normal verification. "
            "Use the full content in brackets "
            "(e.g., for '[7-HP#8707] 7th Hispanic Platoon' use '7-HP#8707'). "
            "If empty, any user with a regiment is rejected."
        ),
        option_type=ConfigOptionType.STRING,
        default="",
        max_length=50,
        group="Verification API",
    ),
    ConfigOption(
        key=ConfigKey.PLAYER_INFO_SECTIONS,
        name="Player information sections",
        description=(
            "Sections to display player information in the moderation message. "
            "Use the 'Fields (3 col)' type to display data in columns."
        ),
        option_type=ConfigOptionType.EMBED_SECTIONS,
        default=[
            {
                "type": "text",
                "title": "Player Information",
                "content": "",
            },
            {
                "type": "fields",
                "inline": True,
                "field_1_name": "Name",
                "field_1_value": "{name}",
                "field_2_name": "Regiment",
                "field_2_value": "{regiment}",
                "field_3_name": "Level",
                "field_3_value": "{level}",
            },
            {
                "type": "fields",
                "inline": True,
                "field_1_name": "Faction",
                "field_1_value": "{faction}",
                "field_2_name": "Shard",
                "field_2_value": "{shard}",
                "field_3_name": "Game time",
                "field_3_value": "{time}",
            },
            {
                "type": "fields",
                "inline": True,
                "field_1_name": "War",
                "field_1_value": "{war}",
                "field_2_name": "Current time",
                "field_2_value": "{war_time}",
                "field_3_name": "",
                "field_3_value": "",
            },
        ],
        placeholders=[
            "name",
            "regiment",
            "level",
            "faction",
            "shard",
            "time",
            "war",
            "war_time",
            "faction_status",
            "shard_status",
            "regiment_status",
            "name_status",
            "time_status",
        ],
        placeholder_games=SHARD_PLACEHOLDER_GAMES,
        group="Verification API",
    ),
]
