"""User messages options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.enums import ConfigKey

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.VERIFICATION_STARTED_MESSAGE,
        name="Verification started",
        description="Message shown to user when starting verification",
        option_type=ConfigOptionType.STRING,
        default="Check your direct messages to continue with verification.",
        max_length=500,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.SCREENSHOTS_RECEIVED_MESSAGE,
        name="Screenshots received",
        description="Confirmation message when user sends screenshots",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "Your screenshots have been received successfully. "
            "A moderator will review your request soon."
        ),
        max_length=2000,
        placeholders=["username", "server_name"],
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_MESSAGE,
        name="Rejection message",
        description="Message sent to user when rejected",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "**Verification rejected**\n\n"
            "Your verification in **{server_name}** has been rejected.\n"
            "**Reason:** {reason}\n\n"
            "You can try again if you wish."
        ),
        max_length=2000,
        placeholders=["username", "server_name", "verification_type", "reason"],
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.WRONG_IMAGES_MESSAGE,
        name="Error: wrong images",
        description="Message when the required number of images is not sent",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "You must send exactly **{screenshot_count}** screenshot(s) in the same message. "
            "Please try again."
        ),
        max_length=2000,
        placeholders=["username", "screenshot_count"],
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.DM_DISABLED_MESSAGE,
        name="Error: DMs disabled",
        description="Message when DM cannot be sent to user",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "I couldn't send you a direct message. "
            "Please enable DMs from server members and try again."
        ),
        max_length=1000,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.ALREADY_PENDING_MESSAGE,
        name="Error: verification pending",
        description="Message when user already has a pending verification",
        option_type=ConfigOptionType.TEXTAREA,
        default="You already have a pending verification request. Please wait.",
        max_length=1000,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.ALREADY_VERIFIED_MESSAGE,
        name="Error: already verified",
        description="Message when user already has verification roles",
        option_type=ConfigOptionType.STRING,
        default="You already have verification roles. You don't need to verify again.",
        max_length=500,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.VERIFICATION_DISABLED_MESSAGE,
        name="Error: verification disabled",
        description="Message shown when verification is not configured",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "⚠️ **Verification not available**\n\n"
            "Verification is temporarily disabled. "
            "Please contact an administrator."
        ),
        max_length=2000,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.REQUEST_NOT_FOUND_MESSAGE,
        name="Error: request not found",
        description="Message when verification request is not found",
        option_type=ConfigOptionType.STRING,
        default="Error: Your verification request was not found.",
        max_length=500,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.NO_PENDING_VERIFICATION_MESSAGE,
        name="Error: no active verification",
        description="Message when user sends DM without having verification in progress",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "You don't have any verification in progress. "
            "If you want to verify, use the verification panel in the server."
        ),
        max_length=1000,
        group="User Messages",
    ),
    ConfigOption(
        key=ConfigKey.PENDING_IN_OTHER_SERVER_MESSAGE,
        name="Error: verification in other server",
        description="Message when user has pending verification in another server",
        option_type=ConfigOptionType.TEXTAREA,
        default=(
            "You already have verification in progress on another server. "
            "You must complete it or wait for it to be processed before starting another."
        ),
        max_length=1000,
        group="User Messages",
    ),
]
