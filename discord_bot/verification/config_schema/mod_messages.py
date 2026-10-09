"""Moderation messages options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.enums import ConfigKey

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.MOD_APPROVED_CONFIRMATION,
        name="Approval confirmation",
        description="Message shown to moderator when approving",
        option_type=ConfigOptionType.STRING,
        default="Verification approved for {username}.",
        max_length=500,
        placeholders=["username"],
        group="Moderation Messages",
    ),
    ConfigOption(
        key=ConfigKey.MOD_REJECTED_CONFIRMATION,
        name="Rejection confirmation",
        description="Message shown to moderator when rejecting",
        option_type=ConfigOptionType.STRING,
        default="Verification rejected for {username}.",
        max_length=500,
        placeholders=["username"],
        group="Moderation Messages",
    ),
    ConfigOption(
        key=ConfigKey.REQUEST_ALREADY_PROCESSED_MESSAGE,
        name="Error: request already processed",
        description="Message when attempting to process an already processed request",
        option_type=ConfigOptionType.STRING,
        default="This request has already been processed.",
        max_length=500,
        group="Moderation Messages",
    ),
    ConfigOption(
        key=ConfigKey.NO_PERMISSION_APPROVE_MESSAGE,
        name="Error: no permission to approve",
        description="Message when moderator does not have permission to approve",
        option_type=ConfigOptionType.STRING,
        default="You do not have permission to approve verifications.",
        max_length=500,
        group="Moderation Messages",
    ),
    ConfigOption(
        key=ConfigKey.NO_PERMISSION_REJECT_MESSAGE,
        name="Error: no permission to reject",
        description="Message when moderator does not have permission to reject",
        option_type=ConfigOptionType.STRING,
        default="You do not have permission to reject verifications.",
        max_length=500,
        group="Moderation Messages",
    ),
]
