"""Ally verification options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.config_schema.placeholders import SHARD_PLACEHOLDER_GAMES
from discord_bot.verification.enums import ConfigKey

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.VERIFICATION_TYPE_ALLY_DISPLAY,
        name="Ally type name",
        description="Name to display for ally verification in messages",
        option_type=ConfigOptionType.STRING,
        default="Ally",
        max_length=50,
        group="Verification (Ally)",
    ),
    ConfigOption(
        key=ConfigKey.DM_INSTRUCTIONS_ALLY_MESSAGE,
        name="DM instructions",
        description="Message sent to user via DM with instructions",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "**Verification Instructions (Ally)**\n\n"
            "Hello {username}! To complete your verification as an ally in **{server_name}**, "
            "send **{screenshot_count}** screenshot(s) in a single message."
        ),
        max_length=4000,
        placeholders=[
            "username",
            "user_mention",
            "server_name",
            "verification_type",
            "expires",
            "screenshot_count",
            "expected_faction",
            "expected_shard",
        ],
        placeholder_games=SHARD_PLACEHOLDER_GAMES,
        group="Verification (Ally)",
    ),
    ConfigOption(
        key=ConfigKey.ALLY_ROLES_ADD,
        name="Roles to add",
        description="Roles that are added when approving ally verification",
        option_type=ConfigOptionType.ROLE_LIST,
        manageable_only=True,
        default=[],
        group="Verification (Ally)",
    ),
    ConfigOption(
        key=ConfigKey.ALLY_ROLES_REMOVE,
        name="Roles to remove",
        description="Roles that are removed when approving ally verification",
        option_type=ConfigOptionType.ROLE_LIST,
        manageable_only=True,
        default=[],
        group="Verification (Ally)",
    ),
    ConfigOption(
        key=ConfigKey.APPROVAL_MESSAGE_ALLY,
        name="Approval message",
        description="Message sent to user when approved as ally",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "**Ally verification approved!**\n\n"
            "Your verification as an ally in **{server_name}** has been approved. "
            "You now have access as an ally to the server."
        ),
        max_length=2000,
        placeholders=["username", "server_name"],
        group="Verification (Ally)",
    ),
]
