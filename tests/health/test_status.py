"""Tests for discord_bot/health/status.py."""

import math
from unittest.mock import MagicMock

import pytest

from discord_bot.health.status import BotStatus, build_status


@pytest.fixture
def bot() -> MagicMock:
    """Connected bot with the periodic check running.

    Returns:
        MagicMock: Bot mock.
    """
    bot = MagicMock()
    bot.is_closed.return_value = False
    bot.latency = 0.0421
    bot.guilds = [MagicMock(), MagicMock()]
    bot.settings.health.enabled = True
    bot.settings.health.watchdog_enabled = True
    bot.settings.health.gateway_timeout_seconds = 600.0
    bot.health_task_alive.return_value = True
    bot.gateway_watchdog.down_for.return_value = None
    return bot


class TestHealthy:
    """A bot with nothing wrong reports ok and its vitals."""

    def test_connected_bot_is_ok(self, bot: MagicMock) -> None:
        """Status ok, no problems, gateway connected."""
        status = build_status(bot=bot)

        assert isinstance(status, BotStatus)
        assert status.status == "ok"
        assert status.problems == []
        assert status.gateway == "connected"
        assert status.disconnected_for_seconds is None

    def test_vitals_are_reported(self, bot: MagicMock) -> None:
        """Latency in whole milliseconds and the guild count help when reading the endpoint."""
        status = build_status(bot=bot)

        assert status.latency_ms == 42
        assert status.guilds == 2
        assert status.health_check == "running"

    def test_unknown_latency_is_null(self, bot: MagicMock) -> None:
        """discord.py returns nan/inf before the first heartbeat; that is not a number to show."""
        bot.latency = math.nan
        assert build_status(bot=bot).latency_ms is None

        bot.latency = math.inf
        assert build_status(bot=bot).latency_ms is None

    def test_short_disconnect_is_still_ok(self, bot: MagicMock) -> None:
        """Below the watchdog timeout a drop is reported but does not fail the check."""
        bot.gateway_watchdog.down_for.return_value = 12.7

        status = build_status(bot=bot)

        assert status.status == "ok"
        assert status.gateway == "disconnected"
        assert status.disconnected_for_seconds == 12

    def test_disabled_periodic_check_is_not_a_problem(self, bot: MagicMock) -> None:
        """interval_minutes=0 is a choice, not a failure."""
        bot.settings.health.enabled = False
        bot.health_task_alive.return_value = None

        status = build_status(bot=bot)

        assert status.status == "ok"
        assert status.health_check == "disabled"


class TestUnhealthy:
    """Each irrecoverable state fails the check with a readable reason."""

    def test_closed_bot_is_an_error(self, bot: MagicMock) -> None:
        """A closed client never reconnects on its own."""
        bot.is_closed.return_value = True

        status = build_status(bot=bot)

        assert status.status == "error"
        assert status.gateway == "closed"
        assert any("closed" in problem for problem in status.problems)

    def test_long_disconnect_is_an_error(self, bot: MagicMock) -> None:
        """Past the watchdog timeout the endpoint agrees the bot is down."""
        bot.gateway_watchdog.down_for.return_value = 601.0

        status = build_status(bot=bot)

        assert status.status == "error"
        assert any("gateway" in problem for problem in status.problems)

    def test_long_disconnect_with_watchdog_off_is_still_an_error(self, bot: MagicMock) -> None:
        """Without a watchdog the operator relies on the endpoint; use the default threshold."""
        bot.settings.health.watchdog_enabled = False
        bot.settings.health.gateway_timeout_seconds = 0.0
        bot.gateway_watchdog.down_for.return_value = 10_000.0

        status = build_status(bot=bot)

        assert status.status == "error"

    def test_dead_health_task_is_an_error(self, bot: MagicMock) -> None:
        """A configured check that is not running means self-repair is gone."""
        bot.health_task_alive.return_value = False

        status = build_status(bot=bot)

        assert status.status == "error"
        assert status.health_check == "stopped"
        assert any("health check" in problem for problem in status.problems)
