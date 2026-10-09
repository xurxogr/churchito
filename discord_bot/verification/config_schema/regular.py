"""Regular verification options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.config_schema.placeholders import SHARD_PLACEHOLDER_GAMES
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.template_url import validate_template_url

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.VERIFICATION_TYPE_REGULAR_DISPLAY,
        name="Normal type name",
        description="Name to display for normal verification in messages",
        option_type=ConfigOptionType.STRING,
        default="Normal",
        max_length=50,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.DM_INSTRUCTIONS_MESSAGE,
        name="DM instructions",
        description="Message sent to user via DM with instructions",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "**Verification Instructions**\n\n"
            "Hello {username}! To complete your verification in **{server_name}**, "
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
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.REGULAR_ROLES_ADD,
        name="Roles to add",
        description="Roles that are added when approving normal verification",
        option_type=ConfigOptionType.ROLE_LIST,
        manageable_only=True,
        default=[],
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.REGULAR_ROLES_REMOVE,
        name="Roles to remove",
        description="Roles that are removed when approving normal verification",
        option_type=ConfigOptionType.ROLE_LIST,
        manageable_only=True,
        default=[],
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.APPROVAL_MESSAGE_REGULAR,
        name="Approval message",
        description="Message sent to user when approved",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "**Verification approved!**\n\n"
            "Your verification in **{server_name}** has been approved. "
            "You now have full access to the server."
        ),
        max_length=2000,
        placeholders=["username", "server_name"],
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_ENABLED,
        name="Member welcome card",
        description=(
            "Post an image with the member's name once they hold every role listed "
            "below. Triggers the moment the last required role is added, however it "
            "got added (verification approval, manual role edit, another bot, etc.)."
        ),
        option_type=ConfigOptionType.BOOLEAN,
        default=False,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_REQUIRED_ROLES,
        name="Welcome card required roles",
        description=(
            "Roles a member must hold, all at once, to trigger the welcome card. "
            "The card is posted only on the update that completes the full set, "
            "not on every later role change."
        ),
        option_type=ConfigOptionType.ROLE_LIST,
        default=[],
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_CHANNEL,
        name="Welcome card channel",
        description=(
            "Channel where the member welcome card is posted. "
            "Only channels where the bot has write permission are shown."
        ),
        option_type=ConfigOptionType.CHANNEL,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_MESSAGE,
        name="Welcome card message",
        description=(
            "Optional text posted together with the welcome card image. "
            "Use {user_mention} to ping the new member. Leave empty to post only the image."
        ),
        option_type=ConfigOptionType.TEXTAREA,
        default="",
        max_length=2000,
        placeholders=[
            "user_mention",
            "username",
            "display_name",
            "name",
            "server_name",
        ],
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_TEMPLATE_URL,
        name="Welcome card template URL",
        description=(
            "URL of the template image (PNG/JPG) onto which the member's name is drawn. "
            "The name is rendered inside the box defined by the coordinates below."
        ),
        option_type=ConfigOptionType.STRING,
        default="",
        max_length=500,
        custom_validator=validate_template_url,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_NAME_SOURCE,
        name="Welcome card name",
        description=(
            "Which name to write on the member's welcome card: the in-game name "
            "read from the verification screenshot, the member's Discord display "
            "name, or the raw Discord username."
        ),
        option_type=ConfigOptionType.TEXT_CHOICE,
        choices=[
            ("In-game name", "in_game"),
            ("Discord display name", "display"),
            ("Discord username", "username"),
        ],
        default="in_game",
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_BOX_X1,
        name="Welcome card text box - left (x1)",
        description="X coordinate (pixels) of the box's top-left corner",
        option_type=ConfigOptionType.INTEGER,
        default=0,
        min_value=0,
        max_value=10000,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_BOX_Y1,
        name="Welcome card text box - top (y1)",
        description="Y coordinate (pixels) of the box's top-left corner",
        option_type=ConfigOptionType.INTEGER,
        default=0,
        min_value=0,
        max_value=10000,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_BOX_X2,
        name="Welcome card text box - right (x2)",
        description="X coordinate (pixels) of the box's bottom-right corner",
        option_type=ConfigOptionType.INTEGER,
        default=0,
        min_value=0,
        max_value=10000,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_BOX_Y2,
        name="Welcome card text box - bottom (y2)",
        description="Y coordinate (pixels) of the box's bottom-right corner",
        option_type=ConfigOptionType.INTEGER,
        default=0,
        min_value=0,
        max_value=10000,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_FONT_COLOR,
        name="Welcome card font color",
        description="Text color in hex format (e.g. #000000 for black)",
        option_type=ConfigOptionType.STRING,
        default="#000000",
        max_length=7,
        group="Verification (Normal)",
    ),
    ConfigOption(
        key=ConfigKey.WELCOME_CARD_MAX_FONT_SIZE,
        name="Welcome card maximum font size",
        description="Largest font size (pt); the text shrinks to fit the box",
        option_type=ConfigOptionType.INTEGER,
        default=120,
        min_value=8,
        max_value=512,
        group="Verification (Normal)",
    ),
]
