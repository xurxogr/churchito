"""Tests for devops settings."""

import pytest

from discord_bot.common.core import AppSettings, get_settings
from discord_bot.common.core.settings.bot import BotSettings
from discord_bot.common.core.settings.database import DatabaseSettings
from discord_bot.common.core.settings.logging import LoggingSettings
from discord_bot.common.core.settings.web import (
    MIN_DISCORD_SNOWFLAKE,
    MIN_SECRET_KEY_LENGTH,
    WebSettings,
)


def test_bot_settings_default() -> None:
    """Test default BotSettings options."""
    settings = BotSettings(token="test_token")

    assert settings.token == "test_token"
    assert settings.command_prefix == "!"
    assert settings.owner_id is None
    assert settings.description == "A Discord bot with cog-based architecture"


def test_logging_settings_default() -> None:
    """Test default LoggingSettings options."""
    settings = LoggingSettings()

    assert settings.log_level == "INFO"
    assert settings.log_file is None
    assert settings.rotate_logs is False
    assert len(settings.loggers) == 0


def test_database_settings_default() -> None:
    """Test default DatabaseSettings options."""
    settings = DatabaseSettings()

    assert settings.url == "sqlite+aiosqlite:///data/bot.db"
    assert settings.echo is False
    assert settings.pool_recycle == 3600


def test_app_settings_creation(test_settings: AppSettings) -> None:
    """Test AppSettings creation.

    Args:
        test_settings (AppSettings): Test application settings instance
    """
    assert test_settings.bot.token == "test_token_123"
    assert test_settings.bot.command_prefix == "!"
    assert test_settings.logging.log_level == "DEBUG"
    assert test_settings.database.url == "sqlite+aiosqlite:///:memory:"


def test_get_settings_singleton() -> None:
    """Test that a singleton is returned."""
    settings1 = get_settings()
    settings2 = get_settings()

    assert settings1 is settings2


class TestWebSettings:
    """Tests for WebSettings."""

    def test_web_settings_default(self) -> None:
        """Test default WebSettings options."""
        settings = WebSettings()

        assert settings.enabled is False
        assert settings.host == "0.0.0.0"
        assert settings.port == 8000
        assert settings.owner_ids == []
        # Only a proxy on the same box may set X-Forwarded-* by default
        assert settings.trusted_hosts == ["127.0.0.1"]

    def test_valid_owner_ids(self) -> None:
        """Test that valid owner_ids are accepted."""
        valid_id = 123456789012345678  # 18 digits, valid
        settings = WebSettings(owner_ids=[valid_id])

        assert settings.owner_ids == [valid_id]

    def test_multiple_valid_owner_ids(self) -> None:
        """Test multiple valid owner_ids."""
        ids = [123456789012345678, 987654321098765432]
        settings = WebSettings(owner_ids=ids)

        assert settings.owner_ids == ids

    def test_invalid_owner_id_too_small(self) -> None:
        """Test that too small owner_id is rejected."""
        invalid_id = 12345  # Too small to be a snowflake

        with pytest.raises(ValueError) as exc_info:
            WebSettings(owner_ids=[invalid_id])

        assert "valid Discord snowflake" in str(exc_info.value)
        assert str(invalid_id) in str(exc_info.value)

    def test_invalid_owner_id_mixed(self) -> None:
        """Test that mix of valid and invalid IDs is rejected."""
        valid_id = 123456789012345678
        invalid_id = 999

        with pytest.raises(ValueError) as exc_info:
            WebSettings(owner_ids=[valid_id, invalid_id])

        assert str(invalid_id) in str(exc_info.value)

    def test_enabled_https_only_requires_secret_key(self) -> None:
        """Test that a production (https_only) dashboard must configure secret_key."""
        with pytest.raises(ValueError) as exc_info:
            WebSettings(enabled=True, https_only=True, secret_key="")

        assert "secret_key" in str(exc_info.value)

    def test_enabled_without_https_only_allows_empty_secret_key(self) -> None:
        """Test that local development (https_only=False) may omit secret_key."""
        settings = WebSettings(enabled=True, https_only=False, secret_key="")

        assert settings.secret_key == ""

    def test_disabled_allows_empty_secret_key(self) -> None:
        """Test that secret_key is not required when the dashboard is disabled."""
        settings = WebSettings(enabled=False, https_only=True, secret_key="")

        assert settings.secret_key == ""

    @pytest.mark.parametrize(
        "placeholder", ["change-this-secret-key", "Your-Secret-Key-Here", " random-secret-key "]
    )
    def test_rejects_placeholder_secret_key(self, placeholder: str) -> None:
        """Template placeholders are refused even for a disabled or local dashboard."""
        with pytest.raises(ValueError) as exc_info:
            WebSettings(enabled=False, secret_key=placeholder)

        assert "placeholder" in str(exc_info.value)

    def test_enabled_https_only_requires_long_secret_key(self) -> None:
        """A production key shorter than MIN_SECRET_KEY_LENGTH is refused."""
        with pytest.raises(ValueError) as exc_info:
            WebSettings(enabled=True, https_only=True, secret_key="x" * (MIN_SECRET_KEY_LENGTH - 1))

        assert str(MIN_SECRET_KEY_LENGTH) in str(exc_info.value)

    def test_enabled_https_only_accepts_long_secret_key(self) -> None:
        """A key of MIN_SECRET_KEY_LENGTH characters passes."""
        key = "x" * MIN_SECRET_KEY_LENGTH
        settings = WebSettings(enabled=True, https_only=True, secret_key=key)

        assert len(settings.secret_key) == MIN_SECRET_KEY_LENGTH

    def test_short_secret_key_allowed_without_https_only(self) -> None:
        """Local development keeps accepting short keys."""
        settings = WebSettings(enabled=True, https_only=False, secret_key="dev")

        assert settings.secret_key == "dev"

    def test_min_discord_snowflake_constant(self) -> None:
        """Test that the MIN_DISCORD_SNOWFLAKE constant is reasonable."""
        # Must be at least 17 digits (Discord started in 2015)
        assert MIN_DISCORD_SNOWFLAKE >= 10**16
        # But not too large
        assert MIN_DISCORD_SNOWFLAKE < 10**18
