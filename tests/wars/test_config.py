"""Tests for the wars configuration schema."""

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.wars.config import (
    COG_NAME,
    DEFAULT_COMMAND_NAME,
    WAR_PLACEHOLDERS,
    WARS_CONFIG_SCHEMA,
    ConfigKey,
)

OPTIONS = {opt.key: opt for opt in WARS_CONFIG_SCHEMA.options}


class TestWarsConfigSchema:
    """The schema drives the dashboard page and the per-guild defaults."""

    def test_identity(self) -> None:
        """Cog name, display name, description and icon are set."""
        assert COG_NAME == "wars"
        assert WARS_CONFIG_SCHEMA.cog_name == COG_NAME
        assert WARS_CONFIG_SCHEMA.display_name == "Wars"
        assert WARS_CONFIG_SCHEMA.description
        assert WARS_CONFIG_SCHEMA.icon

    def test_every_config_key_has_an_option(self) -> None:
        """Each ConfigKey maps to exactly one option and vice versa."""
        assert set(OPTIONS) == {key.value for key in ConfigKey}

    def test_command_name_is_configurable(self) -> None:
        """The command group name is a validated string defaulting to 'war'."""
        option = OPTIONS[ConfigKey.COMMAND_NAME]

        assert option.option_type == ConfigOptionType.STRING
        assert option.default == DEFAULT_COMMAND_NAME == "war"
        assert option.custom_validator is not None
        assert option.custom_validator("war") is None
        assert option.custom_validator("Not Valid!") is not None

    def test_manage_roles_is_a_role_list_nobody_by_default(self) -> None:
        """Start/end are gated by roles chosen in the dashboard; empty grants nobody."""
        option = OPTIONS[ConfigKey.MANAGE_ROLES]

        assert option.option_type == ConfigOptionType.ROLE_LIST
        assert option.default == []

    def test_notification_options(self) -> None:
        """The channel is optional and both announcements are embeds."""
        assert OPTIONS[ConfigKey.NOTIFICATION_CHANNEL].option_type == ConfigOptionType.CHANNEL
        assert OPTIONS[ConfigKey.NOTIFICATION_CHANNEL].default is None
        for key in (ConfigKey.STARTED_NOTIFICATION, ConfigKey.ENDED_NOTIFICATION):
            assert OPTIONS[key].option_type == ConfigOptionType.EMBED
            assert OPTIONS[key].placeholders == WAR_PLACEHOLDERS
            assert OPTIONS[key].default is not None

    def test_text_options_have_defaults(self) -> None:
        """Every response and error text ships with a non-empty default."""
        text_keys = [
            ConfigKey.START_SUCCESS_TEXT,
            ConfigKey.START_UPDATED_TEXT,
            ConfigKey.END_SUCCESS_TEXT,
            ConfigKey.STATUS_ACTIVE_TEXT,
            ConfigKey.STATUS_NONE_TEXT,
            ConfigKey.ALREADY_ACTIVE_TEXT,
            ConfigKey.NO_ACTIVE_WAR_TEXT,
            ConfigKey.NUMBER_NOT_HIGHER_TEXT,
            ConfigKey.INVALID_DATE_TEXT,
            ConfigKey.DATE_IN_FUTURE_TEXT,
            ConfigKey.END_BEFORE_START_TEXT,
            ConfigKey.NO_PERMISSION_TEXT,
        ]
        for key in text_keys:
            option = OPTIONS[key]
            assert option.option_type in (ConfigOptionType.STRING, ConfigOptionType.TEXTAREA)
            assert isinstance(option.default, str) and option.default

    def test_templates_only_use_known_placeholders(self) -> None:
        """Default templates never reference a placeholder the option does not offer."""
        for option in WARS_CONFIG_SCHEMA.options:
            if not option.placeholders:
                continue
            default = option.default
            texts = [default] if isinstance(default, str) else list(default.values())
            for text in texts:
                used = {part.split("}")[0] for part in text.split("{")[1:]}
                assert used <= set(option.placeholders), f"{option.key}: {used}"

    def test_war_templates_offer_every_war_placeholder(self) -> None:
        """Notification and response templates expose the full war placeholder list."""
        for key in (
            ConfigKey.STARTED_NOTIFICATION,
            ConfigKey.ENDED_NOTIFICATION,
            ConfigKey.START_SUCCESS_TEXT,
            ConfigKey.END_SUCCESS_TEXT,
        ):
            assert OPTIONS[key].placeholders == WAR_PLACEHOLDERS

    def test_options_are_grouped(self) -> None:
        """Every option belongs to a group so the dashboard can lay them out."""
        assert all(option.group for option in WARS_CONFIG_SCHEMA.options)
