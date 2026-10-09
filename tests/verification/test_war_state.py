"""Tests for discord_bot/verification/war_state.py."""

import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.war_state import follow_war_state

GUILD_ID = 42
EVENT = {"guild_id": GUILD_ID, "name": "War 124", "war_id": 1}


def _cog(*, config: dict[str, Any], cog_enabled: bool = True, guild_known: bool = True) -> Any:
    """Build a cog stub with a guild, a config and a mocked database session."""
    cog = MagicMock()
    guild = MagicMock()
    guild.id = GUILD_ID
    guild.name = "Guild"
    cog.bot.get_guild.return_value = guild if guild_known else None
    cog._is_cog_enabled = AsyncMock(return_value=cog_enabled)
    cog._get_all_config = AsyncMock(return_value=config)
    cog._check_verification_message = AsyncMock()
    session = AsyncMock()
    cog.bot.database.session.return_value.__aenter__.return_value = session
    cog.session = session
    cog.guild = guild
    return cog


def _patch_config_service(*, ok: bool = True, error: str | None = None) -> Any:
    """Patch ConfigService so set_value reports the given outcome."""
    service = MagicMock()
    service.set_value = AsyncMock(return_value=(ok, error))
    return patch("discord_bot.verification.war_state.ConfigService", return_value=service), service


class TestFollowWarState:
    """Enabling/disabling verification from war events."""

    async def test_unknown_guild_is_ignored(self) -> None:
        """An event from a guild the bot is not in does nothing."""
        cog = _cog(config={ConfigKey.FOLLOW_WAR_STATE: True}, guild_known=False)

        await follow_war_state(cog=cog, data=EVENT, enabled=True)

        cog._get_all_config.assert_not_awaited()
        cog._check_verification_message.assert_not_awaited()

    async def test_event_without_guild_is_ignored(self) -> None:
        """A payload without guild id does nothing."""
        cog = _cog(config={ConfigKey.FOLLOW_WAR_STATE: True})

        await follow_war_state(cog=cog, data={"name": "War 1"}, enabled=True)

        cog.bot.get_guild.assert_not_called()

    async def test_disabled_cog_is_ignored(self) -> None:
        """A guild without the verification cog is left alone."""
        cog = _cog(config={ConfigKey.FOLLOW_WAR_STATE: True}, cog_enabled=False)

        await follow_war_state(cog=cog, data=EVENT, enabled=True)

        cog._get_all_config.assert_not_awaited()

    async def test_option_off_is_ignored(self) -> None:
        """Without the option the war commands never touch verification."""
        cog = _cog(
            config={ConfigKey.FOLLOW_WAR_STATE: False, ConfigKey.VERIFICATION_ENABLED: False}
        )
        patcher, service = _patch_config_service()

        with patcher:
            await follow_war_state(cog=cog, data=EVENT, enabled=True)

        service.set_value.assert_not_awaited()
        cog._check_verification_message.assert_not_awaited()

    @pytest.mark.parametrize(("current", "enabled"), [(True, True), (None, True), (False, False)])
    async def test_already_in_state_is_a_no_op(self, current: bool | None, enabled: bool) -> None:
        """When verification already is in the wanted state nothing is written."""
        config = {ConfigKey.FOLLOW_WAR_STATE: True, ConfigKey.VERIFICATION_ENABLED: current}
        cog = _cog(config=config)
        patcher, service = _patch_config_service()

        with patcher:
            await follow_war_state(cog=cog, data=EVENT, enabled=enabled)

        service.set_value.assert_not_awaited()
        cog._check_verification_message.assert_not_awaited()

    @pytest.mark.parametrize(("current", "enabled"), [(False, True), (True, False), (None, False)])
    async def test_switches_verification_and_refreshes_panel(
        self, current: bool | None, enabled: bool, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The flag is stored, the cache dropped and the panel rebuilt."""
        config = {ConfigKey.FOLLOW_WAR_STATE: True, ConfigKey.VERIFICATION_ENABLED: current}
        cog = _cog(config=config)
        patcher, service = _patch_config_service()

        with patcher, caplog.at_level(logging.INFO, logger="discord_bot.verification.war_state"):
            await follow_war_state(cog=cog, data=EVENT, enabled=enabled)

        service.set_value.assert_awaited_once_with(
            guild_id=GUILD_ID,
            cog_name=COG_NAME,
            key=ConfigKey.VERIFICATION_ENABLED,
            value=enabled,
        )
        cog.session.commit.assert_awaited_once()
        cog._config_cache.invalidate.assert_called_once_with(GUILD_ID)
        cog._check_verification_message.assert_awaited_once_with(guild=cog.guild, recreate=True)
        state = "enabled" if enabled else "disabled"
        assert f"Verification {state} by war 'War 124'" in caplog.text

    async def test_rejected_value_is_logged_and_panel_untouched(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A validation error from the config service is logged, nothing else happens."""
        config = {ConfigKey.FOLLOW_WAR_STATE: True, ConfigKey.VERIFICATION_ENABLED: False}
        cog = _cog(config=config)
        patcher, _ = _patch_config_service(ok=False, error="bad value")

        with patcher, caplog.at_level(logging.WARNING, logger="discord_bot.verification.war_state"):
            await follow_war_state(cog=cog, data=EVENT, enabled=True)

        cog.session.commit.assert_not_awaited()
        cog._check_verification_message.assert_not_awaited()
        assert "Could not enable verification: bad value" in caplog.text
