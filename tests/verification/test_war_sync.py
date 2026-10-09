"""Tests for discord_bot/verification/war_sync.py."""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from discord_bot.common.core.settings.verification import VerificationSettings
from discord_bot.verification.models import WarSyncResult
from discord_bot.verification.war_sync import on_war_changed

EVENT = {"guild_id": 42, "name": "War 124", "war_id": 1}


def _cog(settings: VerificationSettings) -> MagicMock:
    """Build a cog stub whose bot settings carry the given verification settings."""
    cog = MagicMock()
    cog.bot.settings.verification = settings
    return cog


class TestOnWarChanged:
    """Tests for on_war_changed."""

    async def test_skips_without_sync_url(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test that nothing is called when no sync URL can be resolved."""
        cog = _cog(VerificationSettings())

        with (
            patch("discord_bot.verification.war_sync.sync_war", new_callable=AsyncMock) as sync,
            caplog.at_level(logging.DEBUG, logger="discord_bot.verification.war_sync"),
        ):
            await on_war_changed(cog=cog, data=EVENT)

        sync.assert_not_awaited()
        assert "No sync URL configured" in caplog.text

    async def test_calls_api_with_settings(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test that the resolved URL, key and timeout reach the API client."""
        cog = _cog(
            VerificationSettings(
                api_url="https://api.example.com/foxhole/verify", api_key="k", api_timeout=12
            )
        )
        result = WarSyncResult(success=True, status_code=200, war_number=124, war_day=3)

        with (
            patch(
                "discord_bot.verification.war_sync.sync_war",
                new_callable=AsyncMock,
                return_value=result,
            ) as sync,
            caplog.at_level(logging.INFO, logger="discord_bot.verification.war_sync"),
        ):
            await on_war_changed(cog=cog, data=EVENT)

        sync.assert_awaited_once_with(
            url="https://api.example.com/foxhole/sync",
            api_key="k",
            timeout_seconds=12,
            label="war sync guild 42",
        )
        assert "war 124, day 3" in caplog.text

    async def test_logs_warning_on_failure(self, caplog: pytest.LogCaptureFixture) -> None:
        """Test that a failed sync is logged and never raises."""
        cog = _cog(VerificationSettings(sync_url="https://api.example.com/foxhole/sync"))
        result = WarSyncResult(success=False, status_code=503, error_message="down")

        with (
            patch(
                "discord_bot.verification.war_sync.sync_war",
                new_callable=AsyncMock,
                return_value=result,
            ),
            caplog.at_level(logging.WARNING, logger="discord_bot.verification.war_sync"),
        ):
            await on_war_changed(cog=cog, data=EVENT)

        assert "sync failed (status 503): down" in caplog.text
