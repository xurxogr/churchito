"""General options options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.enums import ConfigKey

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.VERIFICATION_ENABLED,
        name="Verification enabled",
        description="Enable or disable the verification system",
        option_type=ConfigOptionType.BOOLEAN,
        default=True,
        group="Options",
    ),
    ConfigOption(
        key=ConfigKey.FOLLOW_WAR_STATE,
        name="Follow war commands",
        description=(
            "Turn verification on when a war starts and off when it ends, "
            "following the war start and end commands"
        ),
        option_type=ConfigOptionType.BOOLEAN,
        default=False,
        group="Options",
    ),
    ConfigOption(
        key=ConfigKey.BLOCKING_ROLES,
        name="Roles that block verification",
        description=(
            "Users with any of these roles will not be able to start verification. "
            "Use to prevent already verified users from verifying again."
        ),
        option_type=ConfigOptionType.ROLE_LIST,
        default=[],
        group="Options",
    ),
    ConfigOption(
        key=ConfigKey.AUTO_REJECT_REVIEW_WINDOW,
        name="Review window (minutes)",
        description=(
            "Minutes during which a moderator can review an auto-rejection. 0 to disable."
        ),
        option_type=ConfigOptionType.INTEGER,
        default=30,
        min_value=0,
        max_value=1440,
        group="Options",
    ),
    ConfigOption(
        key=ConfigKey.SCREENSHOT_TIMEOUT_MINUTES,
        name="Screenshot timeout (minutes)",
        description=(
            "Minutes the user has to send screenshots before the request is "
            "automatically rejected. 0 applies the default limit of 24 hours."
        ),
        option_type=ConfigOptionType.INTEGER,
        default=0,
        min_value=0,
        max_value=1440,
        group="Options",
    ),
]
