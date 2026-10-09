"""Configuration and schema for the wars cog."""

from enum import StrEnum

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.common.utils.command_name import validate_command_name

COG_NAME = "wars"
DEFAULT_COMMAND_NAME = "war"

# Placeholders every war message can use
WAR_PLACEHOLDERS = [
    "name",
    "number",
    "faction",
    "winner_faction",
    "result",
    "status",
    "duration",
    "started_by",
    "started_by_mention",
    "started_at",
    "started_at_relative",
    "ended_by",
    "ended_by_mention",
    "ended_at",
    "ended_at_relative",
]

# Placeholders of the messages that reject a command argument
DATE_PLACEHOLDERS = ["date"]
NUMBER_PLACEHOLDERS = ["number", "last_number"]


class ConfigKey(StrEnum):
    """Configuration keys for the wars cog."""

    COMMAND_NAME = "command_name"
    MANAGE_ROLES = "manage_roles"
    NOTIFICATION_CHANNEL = "notification_channel"
    STARTED_NOTIFICATION = "started_notification"
    ENDED_NOTIFICATION = "ended_notification"
    START_SUCCESS_TEXT = "start_success_text"
    START_UPDATED_TEXT = "start_updated_text"
    END_SUCCESS_TEXT = "end_success_text"
    STATUS_ACTIVE_TEXT = "status_active_text"
    STATUS_NONE_TEXT = "status_none_text"
    ALREADY_ACTIVE_TEXT = "already_active_text"
    NO_ACTIVE_WAR_TEXT = "no_active_war_text"
    NUMBER_NOT_HIGHER_TEXT = "number_not_higher_text"
    INVALID_DATE_TEXT = "invalid_date_text"
    DATE_IN_FUTURE_TEXT = "date_in_future_text"
    END_BEFORE_START_TEXT = "end_before_start_text"
    NO_PERMISSION_TEXT = "no_permission_text"


WARS_CONFIG_SCHEMA = CogConfigSchema(
    cog_name=COG_NAME,
    display_name="Wars",
    description="Mark when a war starts and ends; other features count time within the active war",
    icon="⚔️",
    games=frozenset({Game.FOXHOLE, Game.ANVIL}),
    options=[
        # ===== 1. GENERAL =====
        ConfigOption(
            key=ConfigKey.COMMAND_NAME,
            name="Command name",
            description="Name of the war command group (without slash): /<name> start, end, status",
            option_type=ConfigOptionType.STRING,
            default=DEFAULT_COMMAND_NAME,
            max_length=32,
            custom_validator=validate_command_name,
            group="General",
        ),
        # ===== 2. PERMISSIONS =====
        ConfigOption(
            key=ConfigKey.MANAGE_ROLES,
            name="Roles that can start and end wars",
            description=(
                "Only users with these roles can run the start and end commands. "
                "Anyone can check the status."
            ),
            option_type=ConfigOptionType.ROLE_LIST,
            default=[],
            group="Permissions",
        ),
        # ===== 3. NOTIFICATIONS =====
        ConfigOption(
            key=ConfigKey.NOTIFICATION_CHANNEL,
            name="Notification channel",
            description="Channel announced when a war starts or ends. Leave empty to disable.",
            option_type=ConfigOptionType.CHANNEL,
            default=None,
            group="Notifications",
        ),
        ConfigOption(
            key=ConfigKey.STARTED_NOTIFICATION,
            name="War started announcement",
            description="Embed sent to the notification channel when a war starts",
            option_type=ConfigOptionType.EMBED,
            default={
                "title": "⚔️ {name} has started",
                "description": "Started by {started_by_mention} {started_at_relative}",
            },
            placeholders=WAR_PLACEHOLDERS,
            group="Notifications",
        ),
        ConfigOption(
            key=ConfigKey.ENDED_NOTIFICATION,
            name="War ended announcement",
            description="Embed sent to the notification channel when a war ends",
            option_type=ConfigOptionType.EMBED,
            default={
                "title": "🏁 {name} has ended",
                "description": "Result: {result}. Duration: {duration}",
            },
            placeholders=WAR_PLACEHOLDERS,
            group="Notifications",
        ),
        # ===== 4. RESPONSES =====
        ConfigOption(
            key=ConfigKey.START_SUCCESS_TEXT,
            name="Start response",
            description="Ephemeral message shown to the user after starting a war",
            option_type=ConfigOptionType.STRING,
            default="War **{name}** started.",
            max_length=200,
            placeholders=WAR_PLACEHOLDERS,
            group="Responses",
        ),
        ConfigOption(
            key=ConfigKey.START_UPDATED_TEXT,
            name="Start corrected response",
            description=(
                "Ephemeral message shown when the active war is started again with a new date"
            ),
            option_type=ConfigOptionType.STRING,
            default="War **{name}** now starts at {started_at}.",
            max_length=200,
            placeholders=WAR_PLACEHOLDERS,
            group="Responses",
        ),
        ConfigOption(
            key=ConfigKey.END_SUCCESS_TEXT,
            name="End response",
            description="Ephemeral message shown to the user after ending a war",
            option_type=ConfigOptionType.STRING,
            default="War **{name}** ended after {duration}.",
            max_length=200,
            placeholders=WAR_PLACEHOLDERS,
            group="Responses",
        ),
        ConfigOption(
            key=ConfigKey.STATUS_ACTIVE_TEXT,
            name="Status: active war",
            description="Message shown by the status command while a war is active",
            option_type=ConfigOptionType.TEXTAREA,
            default="**{name}** is active since {started_at_relative} ({duration}).",
            max_length=500,
            placeholders=WAR_PLACEHOLDERS,
            group="Responses",
        ),
        ConfigOption(
            key=ConfigKey.STATUS_NONE_TEXT,
            name="Status: no active war",
            description="Message shown by the status command when no war is active",
            option_type=ConfigOptionType.STRING,
            default="There is no active war.",
            max_length=200,
            group="Responses",
        ),
        # ===== 5. ERROR MESSAGES =====
        ConfigOption(
            key=ConfigKey.ALREADY_ACTIVE_TEXT,
            name="War already active",
            description="Message when starting a war while another one is active",
            option_type=ConfigOptionType.STRING,
            default="**{name}** is still active. End it before starting a new war.",
            max_length=200,
            placeholders=WAR_PLACEHOLDERS,
            group="Error Messages",
        ),
        ConfigOption(
            key=ConfigKey.NO_ACTIVE_WAR_TEXT,
            name="No active war",
            description="Message when ending a war while none is active",
            option_type=ConfigOptionType.STRING,
            default="There is no active war to end.",
            max_length=200,
            group="Error Messages",
        ),
        ConfigOption(
            key=ConfigKey.NUMBER_NOT_HIGHER_TEXT,
            name="War number not higher",
            description="Message when the war number is not above the last recorded war",
            option_type=ConfigOptionType.STRING,
            default=(
                "War number {number} must be higher than the last recorded war ({last_number})."
            ),
            max_length=200,
            placeholders=NUMBER_PLACEHOLDERS,
            group="Error Messages",
        ),
        ConfigOption(
            key=ConfigKey.INVALID_DATE_TEXT,
            name="Invalid date",
            description="Message when the date argument cannot be read",
            option_type=ConfigOptionType.STRING,
            default="Invalid date **{date}**. Use YYYY-MM-DD or YYYY-MM-DD HH:MM (UTC).",
            max_length=200,
            placeholders=DATE_PLACEHOLDERS,
            group="Error Messages",
        ),
        ConfigOption(
            key=ConfigKey.DATE_IN_FUTURE_TEXT,
            name="Date in the future",
            description="Message when the start or end date has not happened yet",
            option_type=ConfigOptionType.STRING,
            default="The date **{date}** is in the future.",
            max_length=200,
            placeholders=DATE_PLACEHOLDERS,
            group="Error Messages",
        ),
        ConfigOption(
            key=ConfigKey.END_BEFORE_START_TEXT,
            name="End before start",
            description="Message when the end date is not after the start of the active war",
            option_type=ConfigOptionType.STRING,
            default="The end date must be after the start of **{name}** ({started_at}).",
            max_length=200,
            placeholders=WAR_PLACEHOLDERS,
            group="Error Messages",
        ),
        ConfigOption(
            key=ConfigKey.NO_PERMISSION_TEXT,
            name="No permission",
            description="Message when the user lacks permission to start or end wars",
            option_type=ConfigOptionType.STRING,
            default="You don't have permission to perform this action.",
            max_length=200,
            group="Error Messages",
        ),
    ],
)
