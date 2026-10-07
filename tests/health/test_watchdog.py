"""Tests for discord_bot/health/watchdog.py."""

import asyncio
import logging
from unittest.mock import MagicMock

import pytest

from discord_bot.health import watchdog as watchdog_module
from discord_bot.health.watchdog import GatewayWatchdog


@pytest.fixture
def bot() -> MagicMock:
    """Bot stub with a short gateway timeout.

    Returns:
        MagicMock: Bot mock.
    """
    bot = MagicMock()
    bot.settings.health.gateway_timeout_seconds = 0.05
    return bot


@pytest.fixture(autouse=True)
def fast_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Poll quickly so the loop tests finish in milliseconds.

    Args:
        monkeypatch (pytest.MonkeyPatch): Pytest monkeypatch.
    """
    monkeypatch.setattr(watchdog_module, "CHECK_INTERVAL", 0.01)


class TestDowntimeTracking:
    """The watchdog remembers when the gateway dropped."""

    def test_connected_from_the_start(self, bot: MagicMock) -> None:
        """Before any disconnect there is no downtime."""
        assert GatewayWatchdog(bot=bot).down_for() is None

    async def test_disconnect_starts_the_clock(self, bot: MagicMock) -> None:
        """After a disconnect the downtime grows."""
        watchdog = GatewayWatchdog(bot=bot)

        watchdog.record_disconnect()
        await asyncio.sleep(0.02)

        down = watchdog.down_for()
        assert down is not None and down >= 0.02

    async def test_repeated_disconnects_keep_the_first_timestamp(self, bot: MagicMock) -> None:
        """Reconnect attempts that fail again must not reset the downtime."""
        watchdog = GatewayWatchdog(bot=bot)

        watchdog.record_disconnect()
        await asyncio.sleep(0.02)
        watchdog.record_disconnect()

        down = watchdog.down_for()
        assert down is not None and down >= 0.02

    def test_reconnect_clears_the_clock(self, bot: MagicMock) -> None:
        """A resume or a fresh ready means the gateway is back."""
        watchdog = GatewayWatchdog(bot=bot)
        watchdog.record_disconnect()

        watchdog.record_connected()

        assert watchdog.down_for() is None


class TestRun:
    """The loop terminates the process only after a long enough outage."""

    async def test_long_outage_terminates_the_process(
        self, bot: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Past the timeout the process is asked to exit so Docker restarts it."""
        terminate = MagicMock()
        watchdog = GatewayWatchdog(bot=bot, terminate=terminate)
        watchdog.record_disconnect()

        with caplog.at_level(logging.CRITICAL):
            await asyncio.wait_for(watchdog.run(), timeout=1)

        terminate.assert_called_once()
        assert "gateway" in caplog.text.lower()

    async def test_short_outage_is_tolerated(self, bot: MagicMock) -> None:
        """discord.py reconnects on its own, so brief drops never restart the bot."""
        terminate = MagicMock()
        watchdog = GatewayWatchdog(bot=bot, terminate=terminate)
        watchdog.record_disconnect()

        task = asyncio.create_task(watchdog.run())
        await asyncio.sleep(0.02)
        watchdog.record_connected()
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        terminate.assert_not_called()

    async def test_connected_bot_never_terminates(self, bot: MagicMock) -> None:
        """With no disconnect on record the loop just keeps polling."""
        terminate = MagicMock()
        watchdog = GatewayWatchdog(bot=bot, terminate=terminate)

        task = asyncio.create_task(watchdog.run())
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        terminate.assert_not_called()

    async def test_cancellation_is_logged_and_propagated(
        self, bot: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Shutdown cancels the task cleanly."""
        watchdog = GatewayWatchdog(bot=bot, terminate=MagicMock())

        with caplog.at_level(logging.INFO):
            task = asyncio.create_task(watchdog.run())
            await asyncio.sleep(0.02)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        assert "stopped" in caplog.text.lower()


class TestDefaultTerminate:
    """The default exit path ends the process with a failure code."""

    def test_exit_process_raises_system_exit_with_code_one(self) -> None:
        """A non-zero exit code makes the container restart policy kick in."""
        with pytest.raises(SystemExit) as exc_info:
            watchdog_module.exit_process()

        assert exc_info.value.code == 1
