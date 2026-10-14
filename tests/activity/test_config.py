"""Tests for the activity cog configuration schema."""

from discord_bot.activity.config import (
    ACTIVITY_CONFIG_SCHEMA,
    COG_NAME,
    ConfigKey,
    RoleRemoval,
    RoleRuleColumn,
    TrackedChannelColumn,
    validate_role_rules,
    validate_tracked_channels,
)
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game


def test_schema_identity() -> None:
    """The schema is registered under the cog name with both options."""
    assert ACTIVITY_CONFIG_SCHEMA.cog_name == COG_NAME == "activity"
    keys = [option.key for option in ACTIVITY_CONFIG_SCHEMA.options]
    assert keys == [
        ConfigKey.TRACKED_CHANNELS,
        ConfigKey.COUNT_MUTED,
        ConfigKey.COUNT_OTHER_GAMES,
        ConfigKey.ROLE_RULES,
        ConfigKey.ROLE_REMOVAL,
    ]


def test_tracked_channels_is_a_voice_channel_or_category_table() -> None:
    """The table has a required voice channel or category column and a required tag column."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.TRACKED_CHANNELS)
    assert option is not None
    assert option.option_type == ConfigOptionType.TABLE
    assert option.default == []
    assert option.columns is not None
    by_key = {column["key"]: column for column in option.columns}
    assert by_key[TrackedChannelColumn.CHANNEL]["type"] == "voice_channel_or_category"
    assert by_key[TrackedChannelColumn.CHANNEL]["required"] is True
    assert by_key[TrackedChannelColumn.TAG]["type"] == "string"
    assert by_key[TrackedChannelColumn.TAG]["max_length"] == 50
    assert option.custom_validator is validate_tracked_channels


def test_count_other_games_defaults_to_off_and_needs_a_game() -> None:
    """Members visibly playing another game don't count unless the guild opts in."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.COUNT_OTHER_GAMES)
    assert option is not None
    assert option.option_type == ConfigOptionType.BOOLEAN
    assert option.default is False
    assert option.games == frozenset({Game.FOXHOLE, Game.ANVIL})


def test_count_muted_defaults_to_on() -> None:
    """Members who hear but do not speak count unless the guild opts out."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.COUNT_MUTED)
    assert option is not None
    assert option.option_type == ConfigOptionType.BOOLEAN
    assert option.default is True


def test_validator_accepts_distinct_channels() -> None:
    """Different channels with any tags pass, including repeated tags."""
    rows = [{"channel": 1, "tag": "front"}, {"channel": 2, "tag": "front"}]
    assert validate_tracked_channels(rows) is None
    assert validate_tracked_channels([]) is None


def test_validator_rejects_duplicate_channel() -> None:
    """The same channel cannot carry two tags."""
    rows = [{"channel": 1, "tag": "front"}, {"channel": 1, "tag": "logi"}]
    error = validate_tracked_channels(rows)
    assert error is not None
    assert "Row 2" in error
    assert "already" in error


def test_validator_rejects_blank_tag() -> None:
    """A tag made of spaces is rejected with the row number."""
    error = validate_tracked_channels([{"channel": 1, "tag": "   "}])
    assert error is not None
    assert "Row 1" in error
    assert "blank" in error


def test_role_rules_table_columns() -> None:
    """The rules table has an optional tag, required hours and a manageable role."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.ROLE_RULES)
    assert option is not None
    assert option.option_type == ConfigOptionType.TABLE
    assert option.columns is not None
    by_key = {column["key"]: column for column in option.columns}
    assert by_key[RoleRuleColumn.TAG]["required"] is False
    assert by_key[RoleRuleColumn.MIN_HOURS]["type"] == "integer"
    assert by_key[RoleRuleColumn.ROLE]["type"] == "role"
    assert by_key[RoleRuleColumn.ROLE]["manageable_only"] is True
    assert option.custom_validator is validate_role_rules


def test_role_removal_defaults_to_next_war_start() -> None:
    """Roles stay between wars unless the guild picks another moment."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.ROLE_REMOVAL)
    assert option is not None
    assert option.option_type == ConfigOptionType.TEXT_CHOICE
    assert option.default == RoleRemoval.WAR_START
    assert [value for _label, value in option.choices or []] == list(RoleRemoval)


def test_role_rules_validator_accepts_distinct_rules() -> None:
    """Different tags or roles may coexist, including the same role for two tags."""
    rows = [
        {"tag": "front", "min_hours": 10, "role": 1},
        {"tag": "", "min_hours": 5, "role": 1},
        {"tag": "front", "min_hours": 1, "role": 2},
    ]
    assert validate_role_rules(rows) is None
    assert validate_role_rules([]) is None


def test_role_rules_validator_rejects_bad_hours() -> None:
    """Hours must be a whole number of at least one."""
    for hours in (0, -3, "5", 2.5, True, None):
        error = validate_role_rules([{"tag": "", "min_hours": hours, "role": 1}])
        assert error is not None, hours
        assert "Row 1" in error


def test_role_rules_validator_rejects_duplicate_tag_and_role() -> None:
    """The same tag and role cannot appear twice, whatever the spelling of the tag."""
    rows = [
        {"tag": "Front", "min_hours": 10, "role": 1},
        {"tag": " front ", "min_hours": 20, "role": 1},
    ]
    error = validate_role_rules(rows)
    assert error is not None
    assert "Row 2" in error
