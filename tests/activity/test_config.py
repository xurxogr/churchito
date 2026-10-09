"""Tests for the activity cog configuration schema."""

from discord_bot.activity.config import (
    ACTIVITY_CONFIG_SCHEMA,
    COG_NAME,
    ConfigKey,
    TrackedChannelColumn,
    validate_tracked_channels,
)
from discord_bot.common.enums.config_option_type import ConfigOptionType


def test_schema_identity() -> None:
    """The schema is registered under the cog name with both options."""
    assert ACTIVITY_CONFIG_SCHEMA.cog_name == COG_NAME == "activity"
    keys = [option.key for option in ACTIVITY_CONFIG_SCHEMA.options]
    assert keys == [ConfigKey.TRACKED_CHANNELS, ConfigKey.COUNT_MUTED]


def test_tracked_channels_is_a_voice_channel_table() -> None:
    """The table has a required voice channel column and a required tag column."""
    option = ACTIVITY_CONFIG_SCHEMA.get_option(ConfigKey.TRACKED_CHANNELS)
    assert option is not None
    assert option.option_type == ConfigOptionType.TABLE
    assert option.default == []
    assert option.columns is not None
    by_key = {column["key"]: column for column in option.columns}
    assert by_key[TrackedChannelColumn.CHANNEL]["type"] == "voice_channel"
    assert by_key[TrackedChannelColumn.CHANNEL]["required"] is True
    assert by_key[TrackedChannelColumn.TAG]["type"] == "string"
    assert by_key[TrackedChannelColumn.TAG]["max_length"] == 50
    assert option.custom_validator is validate_tracked_channels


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
