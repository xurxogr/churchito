"""Moderation panel options of the verification config schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.verification.config_schema.placeholders import SHARD_PLACEHOLDER_GAMES
from discord_bot.verification.enums import ConfigKey

OPTIONS: list[ConfigOption] = [
    ConfigOption(
        key=ConfigKey.MOD_NOTIFICATION_CHANNEL,
        name="Moderation channel",
        description=(
            "Channel where moderators receive verification notifications. "
            "Only channels where the bot has write permission are shown."
        ),
        option_type=ConfigOptionType.CHANNEL,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.TRACKER_TITLE,
        name="Tracker title",
        description=(
            "Title of the message with the list of pending verifications. "
            "Leave empty to disable the tracker."
        ),
        option_type=ConfigOptionType.STRING,
        default="📋 Pending Verifications",
        max_length=100,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.MOD_ROLES,
        name="Moderator roles",
        description="Roles that can approve/reject verifications",
        option_type=ConfigOptionType.ROLE_LIST,
        default=[],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.MOD_EMBED_REGULAR,
        name="Moderation embed (Normal)",
        description="Embed configuration for normal verifications",
        option_type=ConfigOptionType.EMBED,
        default={
            "color": "#FFA500",
            "sections": [
                {
                    "type": "text",
                    "content": (
                        "**User:** {user_mention} ({username})\n"
                        "**Type:** {verification_type}\n"
                        "**Date:** {created_at}\n\n"
                        "{status}"
                    ),
                }
            ],
        },
        placeholders=[
            "username",
            "user_mention",
            "user_display_name",
            "user_avatar_url",
            "verification_type",
            "status",
            "created_at",
            "created_at_relative",
            "faction_status",
            "shard_status",
            "regiment_status",
            "name_status",
            "time_status",
            "api_status",
            "steam_status",
            "steam_profile_url",
            "steam_profile_link",
        ],
        placeholder_games=SHARD_PLACEHOLDER_GAMES,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.MOD_EMBED_ALLY,
        name="Moderation embed (Ally)",
        description="Embed configuration for ally verifications",
        option_type=ConfigOptionType.EMBED,
        default={
            "color": "#FFA500",
            "sections": [
                {
                    "type": "text",
                    "content": (
                        "**User:** {user_mention} ({username})\n"
                        "**Type:** {verification_type}\n"
                        "**Date:** {created_at}\n\n"
                        "{status}"
                    ),
                }
            ],
        },
        placeholders=[
            "username",
            "user_mention",
            "user_display_name",
            "user_avatar_url",
            "verification_type",
            "status",
            "created_at",
            "created_at_relative",
            "faction_status",
            "shard_status",
            "regiment_status",
            "name_status",
            "time_status",
            "api_status",
            "steam_status",
            "steam_profile_url",
            "steam_profile_link",
        ],
        placeholder_games=SHARD_PLACEHOLDER_GAMES,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.MOD_PING_MESSAGE,
        name="Moderator ping message",
        description=(
            "Message sent to notify moderators when there is a pending verification. "
            "Use {roles} to mention roles. Leave empty to not send ping."
        ),
        option_type=ConfigOptionType.STRING,
        default="{roles} - New verification pending review",
        max_length=500,
        placeholders=["roles"],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.DELETE_PROCESSED_MESSAGES,
        name="Delete processed messages",
        description="Delete messages from moderation channel after approving/rejecting",
        option_type=ConfigOptionType.BOOLEAN,
        default=False,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.ACCEPT_BUTTON_TEXT,
        name="Accept button text",
        description=(
            "Text of the accept button for moderators. "
            "Use {verification_type} to show the verification type."
        ),
        option_type=ConfigOptionType.STRING,
        default="Accept",
        max_length=80,
        placeholders=["verification_type"],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_BUTTON_TEXT,
        name="Reject button text",
        description="Text of the reject button for moderators",
        option_type=ConfigOptionType.STRING,
        default="Reject",
        max_length=80,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REVIEW_BUTTON_TEXT,
        name="Review button text",
        description="Text of the button to review auto-rejections",
        option_type=ConfigOptionType.STRING,
        default="Review",
        max_length=80,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.HISTORY_LABEL,
        name="History label",
        description="Text for the history section in the review message",
        option_type=ConfigOptionType.STRING,
        default="History",
        max_length=50,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.STATUS_AWAITING_SCREENSHOTS,
        name="Status: Awaiting screenshots",
        description="Status text when waiting for user to send screenshots",
        option_type=ConfigOptionType.STRING,
        default="⏳ **Status:** Awaiting screenshots...",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.STATUS_PENDING_REVIEW,
        name="Status: Pending review",
        description="Status text when screenshots are ready for review",
        option_type=ConfigOptionType.STRING,
        default="🔍 **Status:** Pending review",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.STATUS_READY_FOR_APPROVAL,
        name="Status: Ready for approval",
        description=(
            "Status text when automatic checks pass but requires manual approval. "
            "Use {roles} to mention the roles that can approve."
        ),
        option_type=ConfigOptionType.STRING,
        default="✅ **Status:** Ready for approval - {roles}",
        max_length=300,
        placeholders=["roles"],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.STATUS_APPROVED,
        name="Status: Approved",
        description="Status text when verification was approved",
        option_type=ConfigOptionType.STRING,
        default="✅ **Status:** Approved by {moderator}",
        max_length=200,
        placeholders=["moderator", "moderator_display_name"],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.STATUS_REJECTED,
        name="Status: Rejected",
        description="Status text when verification was rejected",
        option_type=ConfigOptionType.STRING,
        default="❌ **Status:** Rejected by {moderator}\n**Reason:** {reason}",
        max_length=200,
        placeholders=["moderator", "moderator_display_name", "reason"],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.STATUS_CANCELLED,
        name="Status: Cancelled",
        description="Status text when verification was cancelled",
        option_type=ConfigOptionType.STRING,
        default="🚫 **Status:** Cancelled (user left the server)",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_SCREENSHOT_TIMEOUT,
        name="Rejection: Screenshot timeout",
        description="Reason when user does not send screenshots in time",
        option_type=ConfigOptionType.STRING,
        default="Timeout waiting for screenshots",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_WRONG_CAPTURES,
        name="Rejection: Wrong screenshots",
        description="Reason when screenshots are incorrect or unreadable (API error 422)",
        option_type=ConfigOptionType.STRING,
        default="Screenshots incorrect or unreadable",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_NAME_MISMATCH,
        name="Rejection: Name mismatch",
        description="Reason when game name does not match Discord",
        option_type=ConfigOptionType.STRING,
        default="Username does not match",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_HAS_REGIMENT,
        name="Rejection: Has regiment",
        description="Reason when user already belongs to a regiment",
        option_type=ConfigOptionType.STRING,
        default="User already belongs to a regiment",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_TIME_DIFF,
        name="Rejection: Old screenshot",
        description="Reason when screenshot is too old",
        option_type=ConfigOptionType.STRING,
        default="Screenshot too old",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_WRONG_SHARD,
        name="Rejection: Wrong shard",
        description="Reason when shard is incorrect. Use {shard} for the expected one",
        option_type=ConfigOptionType.STRING,
        default="Wrong shard, must be {shard}",
        max_length=200,
        placeholders=["shard"],
        games=frozenset({Game.FOXHOLE}),
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECT_WRONG_FACTION,
        name="Rejection: Wrong faction",
        description="Reason when faction is incorrect. Use {faction} for the expected one",
        option_type=ConfigOptionType.STRING,
        default="Wrong faction, must be {faction}",
        max_length=200,
        placeholders=["faction"],
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_SELECT_PLACEHOLDER,
        name="Rejection selector placeholder",
        description="Placeholder text for the rejection reason selector",
        option_type=ConfigOptionType.STRING,
        default="Select rejection reason...",
        max_length=100,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_SELECT_MESSAGE,
        name="Rejection selector message",
        description="Message shown to moderator before the rejection reason selector",
        option_type=ConfigOptionType.STRING,
        default="Select rejection reason:",
        max_length=200,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_OTHER_LABEL,
        name="'Other reason' label",
        description="Text of the option to write a custom reason",
        option_type=ConfigOptionType.STRING,
        default="Other reason...",
        max_length=100,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_OTHER_DESCRIPTION,
        name="'Other reason' description",
        description="Description of the option to write a custom reason",
        option_type=ConfigOptionType.STRING,
        default="Write a custom reason",
        max_length=100,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_MODAL_TITLE,
        name="Rejection modal title",
        description="Title of the modal to write a custom reason",
        option_type=ConfigOptionType.STRING,
        default="Rejection Reason",
        max_length=45,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_MODAL_LABEL,
        name="Rejection modal field label",
        description="Label of the text field in the rejection modal",
        option_type=ConfigOptionType.STRING,
        default="Reason",
        max_length=45,
        group="Moderation Panel",
    ),
    ConfigOption(
        key=ConfigKey.REJECTION_MODAL_PLACEHOLDER,
        name="Rejection modal placeholder",
        description="Help text in the rejection modal text field",
        option_type=ConfigOptionType.STRING,
        default="Explain why the verification is rejected...",
        max_length=100,
        group="Moderation Panel",
    ),
]
