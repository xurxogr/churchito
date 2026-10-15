"""Tests for the activity cog configuration schema."""

from discord_bot.activity.config import ACTIVITY_CONFIG_SCHEMA, COG_NAME, TAG_REFERENCE
from discord_bot.activity.enums import (
    ConfigKey,
    RoleRemoval,
    RoleRuleColumn,
    TagColumn,
    TagMode,
    TrackedChannelColumn,
)
from discord_bot.activity.validation import (
    CROSS_CHECKED_KEYS,
    validate_role_rules,
    validate_tag_references,
    validate_tags,
    validate_tracked_channels,
)
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game


def test_schema_identity() -> None:
    """The schema is registered under the cog name, tags first, and checks tables together."""
    assert ACTIVITY_CONFIG_SCHEMA.cog_name == COG_NAME == "activity"
    assert ACTIVITY_CONFIG_SCHEMA.config_validator is validate_tag_references
    assert ACTIVITY_CONFIG_SCHEMA.config_validator_keys == CROSS_CHECKED_KEYS
    keys = [option.key for option in ACTIVITY_CONFIG_SCHEMA.options]
    assert keys == [
        ConfigKey.TAGS,
        ConfigKey.TRACKED_CHANNELS,
        ConfigKey.TRACKED_TEXT_CHANNELS,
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
    assert by_key[TrackedChannelColumn.TAG]["type"] == "table_ref"
    assert by_key[TrackedChannelColumn.TAG]["source"] == TAG_REFERENCE
    assert option.custom_validator is validate_tracked_channels


def test_tags_table() -> None:
    """A required tag name and a required mode, cumulative or ladder."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.TAGS)
    assert option is not None
    assert option.default == []
    by_key = {column["key"]: column for column in option.columns or []}
    assert by_key[TagColumn.TAG]["type"] == "string"
    assert by_key[TagColumn.TAG]["max_length"] == 50
    assert [value for _label, value in by_key[TagColumn.MODE]["choices"]] == list(TagMode)
    assert option.custom_validator is validate_tags
    assert TAG_REFERENCE == {"option": ConfigKey.TAGS, "column": TagColumn.TAG}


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


def test_role_rules_table_columns() -> None:
    """The rules table picks a defined tag, required hours and a manageable role."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.ROLE_RULES)
    assert option is not None
    assert option.option_type == ConfigOptionType.TABLE
    assert option.columns is not None
    by_key = {column["key"]: column for column in option.columns}
    assert by_key[RoleRuleColumn.TAG]["required"] is True
    assert by_key[RoleRuleColumn.TAG]["type"] == "table_ref"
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
