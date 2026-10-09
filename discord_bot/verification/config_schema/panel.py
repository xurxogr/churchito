"""Verification panel options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.enums import ConfigKey

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.VERIFICATION_CHANNEL,
        name="Verification channel",
        description=(
            "Channel where the verification panel with buttons is published. "
            "Only channels where the bot has write permission are shown."
        ),
        option_type=ConfigOptionType.CHANNEL,
        group="Verification Panel",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_PANEL_MESSAGE,
        name="Panel message",
        description=(
            "Message that appears in the verification panel. "
            "If you include an image URL (ending in .png, .jpg, .gif, etc.) "
            "it will be displayed as an image in the embed."
        ),
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "**Welcome to {server_name}!**\n\n"
            "To access the server, you need to verify. "
            "Click the corresponding button to get started."
        ),
        max_length=4000,
        placeholders=["server_name"],
        group="Verification Panel",
    ),
    ConfigOption(
        key=ConfigKey.VERIFY_BUTTON_TEXT,
        name="Verify button text",
        description="Text of the normal verification button",
        option_type=ConfigOptionType.STRING,
        default="Verify",
        max_length=80,
        group="Verification Panel",
    ),
    ConfigOption(
        key=ConfigKey.VERIFY_ALLY_BUTTON_TEXT,
        name="Ally button text",
        description="Text of the ally verification button",
        option_type=ConfigOptionType.STRING,
        default="Verify as Ally",
        max_length=80,
        group="Verification Panel",
    ),
    ConfigOption(
        key=ConfigKey.HEALTH_CHECK_INTERVAL,
        name="Health check interval (minutes)",
        description="Frequency of panel verification (0 to disable)",
        option_type=ConfigOptionType.INTEGER,
        default=30,
        min_value=0,
        max_value=1440,
        group="Verification Panel",
    ),
]
