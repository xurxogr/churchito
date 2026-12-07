"""Tests for stockpile configuration schema."""

import pytest

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.stockpile.config import COG_NAME, STOCKPILE_CONFIG_SCHEMA
from discord_bot.stockpile.enums import ConfigKey, ShowMode


class TestStockpileConfigSchema:
    """Tests for STOCKPILE_CONFIG_SCHEMA."""

    def test_cog_name(self) -> None:
        """Test cog name is correct."""
        assert COG_NAME == "stockpile"
        assert STOCKPILE_CONFIG_SCHEMA.cog_name == "stockpile"

    def test_display_name(self) -> None:
        """Test display name is set."""
        assert STOCKPILE_CONFIG_SCHEMA.display_name == "Stockpile"

    def test_has_description(self) -> None:
        """Test schema has description."""
        assert STOCKPILE_CONFIG_SCHEMA.description is not None
        assert len(STOCKPILE_CONFIG_SCHEMA.description) > 0

    def test_has_icon(self) -> None:
        """Test schema has icon."""
        assert STOCKPILE_CONFIG_SCHEMA.icon is not None

    def test_command_name_options(self) -> None:
        """Test command name options exist."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        assert ConfigKey.ADD_COMMAND_NAME in options
        assert ConfigKey.SHOW_COMMAND_NAME in options
        assert ConfigKey.DELETE_COMMAND_NAME in options

        # Check they are STRING type
        assert options[ConfigKey.ADD_COMMAND_NAME].option_type == ConfigOptionType.STRING
        assert options[ConfigKey.SHOW_COMMAND_NAME].option_type == ConfigOptionType.STRING
        assert options[ConfigKey.DELETE_COMMAND_NAME].option_type == ConfigOptionType.STRING

        # Check defaults
        assert options[ConfigKey.ADD_COMMAND_NAME].default == "stockpile_add"
        assert options[ConfigKey.SHOW_COMMAND_NAME].default == "stockpile_show"
        assert options[ConfigKey.DELETE_COMMAND_NAME].default == "stockpile_delete"

    def test_permission_options(self) -> None:
        """Test permission options exist."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        assert ConfigKey.ADD_ROLES in options
        assert ConfigKey.DELETE_ROLES in options
        assert ConfigKey.ALLOWED_VIEW_ROLES in options

        # Check they are ROLE_LIST type
        assert options[ConfigKey.ADD_ROLES].option_type == ConfigOptionType.ROLE_LIST
        assert options[ConfigKey.DELETE_ROLES].option_type == ConfigOptionType.ROLE_LIST
        assert options[ConfigKey.ALLOWED_VIEW_ROLES].option_type == ConfigOptionType.ROLE_LIST

        # Check defaults are empty lists
        assert options[ConfigKey.ADD_ROLES].default == []
        assert options[ConfigKey.DELETE_ROLES].default == []
        assert options[ConfigKey.ALLOWED_VIEW_ROLES].default == []

    def test_message_options(self) -> None:
        """Test message options exist."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        message_keys = [
            ConfigKey.ADD_SUCCESS_TEXT,
            ConfigKey.SHOW_LOCATION_EMBED,
            ConfigKey.SHOW_EMPTY_EMBED,
            ConfigKey.DELETE_SUCCESS_TEXT,
            ConfigKey.NO_PERMISSION_TEXT,
            ConfigKey.NOT_FOUND_TEXT,
            ConfigKey.INVALID_CODE_TEXT,
            ConfigKey.INVALID_ROLES_TEXT,
        ]

        for key in message_keys:
            assert key in options, f"Missing option: {key}"
            assert options[key].default is not None, f"No default for: {key}"

    def test_add_success_text_placeholders(self) -> None:
        """Test add success text has correct placeholders."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        opt = options[ConfigKey.ADD_SUCCESS_TEXT]
        assert opt.placeholders is not None
        assert "name" in opt.placeholders
        assert "hex" in opt.placeholders
        assert "city" in opt.placeholders
        assert "code" in opt.placeholders

    def test_show_location_embed_placeholders(self) -> None:
        """Test show location embed has correct placeholders."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        opt = options[ConfigKey.SHOW_LOCATION_EMBED]
        assert opt.placeholders is not None
        assert "name" in opt.placeholders
        assert "code" in opt.placeholders
        assert "creator" in opt.placeholders
        assert "hex" in opt.placeholders
        assert "city" in opt.placeholders

    def test_show_mode_option(self) -> None:
        """Test the show mode choice defaults to detailed and offers compact."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        opt = options[ConfigKey.SHOW_MODE]
        assert opt.option_type == ConfigOptionType.TEXT_CHOICE
        assert opt.default == ShowMode.DETAILED
        assert opt.choices is not None
        assert {value for _, value in opt.choices} == {ShowMode.DETAILED, ShowMode.COMPACT}
        assert opt.group == "Show Command"

    def test_show_compact_templates(self) -> None:
        """Test the compact templates: header may be emptied, item has the basic placeholders."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        header = options[ConfigKey.SHOW_COMPACT_HEADER_TEXT]
        assert header.option_type == ConfigOptionType.STRING
        assert header.default
        assert header.placeholders is not None
        assert set(header.placeholders) == {"hex", "city", "count"}
        assert header.group == "Show Command"

        item = options[ConfigKey.SHOW_COMPACT_ITEM_TEXT]
        assert item.option_type == ConfigOptionType.STRING
        assert item.default
        assert item.placeholders is not None
        assert set(item.placeholders) == {"name", "code", "hex", "city"}
        assert item.group == "Show Command"

    def test_clear_command_options(self) -> None:
        """Test the clear command: nobody may run it by default and its texts have defaults."""
        options = {opt.key: opt for opt in STOCKPILE_CONFIG_SCHEMA.options}

        assert options[ConfigKey.CLEAR_COMMAND_NAME].default == "stockpile_clear"
        assert options[ConfigKey.CLEAR_ROLES].option_type == ConfigOptionType.ROLE_LIST
        assert options[ConfigKey.CLEAR_ROLES].default == []

        for key in (
            ConfigKey.CLEAR_CONFIRM_TEXT,
            ConfigKey.CLEAR_CONFIRM_BUTTON_TEXT,
            ConfigKey.CLEAR_CANCEL_BUTTON_TEXT,
            ConfigKey.CLEAR_SUCCESS_TEXT,
            ConfigKey.CLEAR_CANCELLED_TEXT,
            ConfigKey.CLEAR_EMPTY_TEXT,
            ConfigKey.CLEAR_NOTIFICATION_TEXT,
        ):
            assert options[key].default, f"No default for: {key}"
            assert options[key].group == "Clear Command"

        assert options[ConfigKey.CLEAR_CONFIRM_TEXT].placeholders == ["count"]
        assert set(options[ConfigKey.CLEAR_NOTIFICATION_TEXT].placeholders or []) == {
            "count",
            "cleared_by",
            "cleared_by_mention",
        }

    def test_all_options_have_group(self) -> None:
        """Test all options have a group assigned."""
        for opt in STOCKPILE_CONFIG_SCHEMA.options:
            assert opt.group is not None, f"Option {opt.key} has no group"
            assert len(opt.group) > 0, f"Option {opt.key} has empty group"

    def test_groups_are_valid(self) -> None:
        """Test all groups are from expected set."""
        expected_groups = {
            "General",
            "Permissions",
            "Add Command",
            "Show Command",
            "Delete Command",
            "Edit Command",
            "Clear Command",
            "Pinned Message",
            "Error Messages",
        }
        actual_groups = {opt.group for opt in STOCKPILE_CONFIG_SCHEMA.options}

        assert actual_groups == expected_groups


class TestConfigKey:
    """Tests for ConfigKey enum."""

    def test_all_keys_are_strings(self) -> None:
        """Test all config keys are strings."""
        # Get all attributes that don't start with underscore
        keys = [getattr(ConfigKey, attr) for attr in dir(ConfigKey) if not attr.startswith("_")]

        for key in keys:
            assert isinstance(key, str), f"Key {key} is not a string"

    def test_key_values_are_snake_case(self) -> None:
        """Test all key values are snake_case."""
        keys = [getattr(ConfigKey, attr) for attr in dir(ConfigKey) if not attr.startswith("_")]

        for key in keys:
            assert key == key.lower(), f"Key {key} is not lowercase"
            assert " " not in key, f"Key {key} contains spaces"


class TestCommandNameValidation:
    """Command name options only accept names Discord will register."""

    @pytest.mark.parametrize(
        "key",
        [
            ConfigKey.ADD_COMMAND_NAME,
            ConfigKey.SHOW_COMMAND_NAME,
            ConfigKey.DELETE_COMMAND_NAME,
            ConfigKey.EDIT_COMMAND_NAME,
        ],
    )
    def test_rejects_names_discord_would_refuse(self, key: str) -> None:
        """Uppercase or spaced names are rejected at save time."""
        option = STOCKPILE_CONFIG_SCHEMA.get_option(key)

        assert option is not None
        assert option.validate_value("Añadir_stockpile")[0] is False
        assert option.validate_value("añadir stockpile")[0] is False

    def test_accepts_lowercase_unicode_names(self) -> None:
        """A lowercase name with 'ñ' is valid."""
        option = STOCKPILE_CONFIG_SCHEMA.get_option(ConfigKey.ADD_COMMAND_NAME)

        assert option is not None
        assert option.validate_value("añadir_stockpile") == (True, None)
