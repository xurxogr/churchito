"""Tests for discord_bot/common/core/settings/verification.py."""

from discord_bot.common.core.settings.verification import VerificationSettings


class TestVerificationSettings:
    """Tests for VerificationSettings."""

    def test_default_values(self) -> None:
        """Test default values."""
        settings = VerificationSettings()

        assert settings.api_url == ""
        assert settings.api_key == ""
        assert settings.api_timeout == 30
        assert settings.sync_url == ""

    def test_resolved_sync_url_prefers_explicit_value(self) -> None:
        """Test that an explicit sync_url wins over the derived one."""
        settings = VerificationSettings(
            api_url="https://api.example.com/foxhole/verify",
            sync_url="https://other.example.com/sync",
        )

        assert settings.resolved_sync_url() == "https://other.example.com/sync"

    def test_resolved_sync_url_derived_from_verify_url(self) -> None:
        """Test that /verify is swapped for /sync when sync_url is empty."""
        settings = VerificationSettings(api_url="https://api.example.com/foxhole/verify/")

        assert settings.resolved_sync_url() == "https://api.example.com/foxhole/sync"

    def test_resolved_sync_url_empty_when_not_derivable(self) -> None:
        """Test that a verify URL without the /verify suffix yields no sync URL."""
        assert VerificationSettings().resolved_sync_url() == ""
        assert VerificationSettings(api_url="https://api.example.com/ocr").resolved_sync_url() == ""

    def test_custom_values(self) -> None:
        """Test custom values."""
        settings = VerificationSettings(
            api_url="https://api.example.com/verify",
            api_key="test-key",
            api_timeout=60,
        )

        assert settings.api_url == "https://api.example.com/verify"
        assert settings.api_key == "test-key"
        assert settings.api_timeout == 60

    def test_api_url_empty_disables_verification(self) -> None:
        """Test that empty URL indicates verification is disabled."""
        settings = VerificationSettings(api_url="")

        # Empty string is falsy, used to check if API is configured
        assert not settings.api_url
