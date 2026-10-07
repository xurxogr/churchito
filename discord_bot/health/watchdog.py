"""End the process when the gateway stays down for too long.

discord.py reconnects by itself after a drop, so a watchdog must not react to
every disconnect. What it catches is the stuck case: the reconnect loop keeps
failing, or the client gave up, and the process sits there serving the web
dashboard with a dead bot behind it. Docker restarts a container whose process
exits, not one it merely marks unhealthy, so the repair is to exit with a
failure code and let the restart policy bring a fresh process up.

The watchdog knows nothing about the bot: the bot feeds it gateway events and
it keeps a clock.
"""

import asyncio
import logging
import sys
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)

# Seconds between looks at the downtime clock
CHECK_INTERVAL = 15.0


def exit_process() -> None:
    """Terminate the process with a failure code.

    Raised inside a task, SystemExit propagates out of the event loop and
    ``asyncio.run`` tears everything down.

    Raises:
        SystemExit: Always, with exit code 1.
    """
    sys.exit(1)


class GatewayWatchdog:
    """Track gateway downtime and exit the process past the configured timeout."""

    def __init__(
        self, *, timeout_seconds: float, terminate: Callable[[], None] = exit_process
    ) -> None:
        """Create a watchdog.

        Args:
            timeout_seconds (float): Downtime after which the process exits.
            terminate (Callable[[], None]): Called once the timeout is exceeded.
        """
        self.timeout_seconds = timeout_seconds
        self._terminate = terminate
        self._down_since: float | None = None

    def record_disconnect(self) -> None:
        """Start the downtime clock, keeping the first timestamp across retries."""
        if self._down_since is None:
            self._down_since = time.monotonic()

    def record_connected(self) -> None:
        """Clear the downtime clock after a resume or a fresh session."""
        self._down_since = None

    def down_for(self) -> float | None:
        """Seconds since the gateway dropped.

        Returns:
            float | None: Downtime in seconds, None while connected.
        """
        if self._down_since is None:
            return None
        return time.monotonic() - self._down_since

    async def run(self) -> None:
        """Poll the downtime clock until the timeout passes or the task is cancelled."""
        timeout = self.timeout_seconds
        logger.info(f"Gateway watchdog started (exit after {timeout:.0f}s offline)")
        try:
            while True:
                await asyncio.sleep(CHECK_INTERVAL)
                down = self.down_for()
                if down is None or down < timeout:
                    continue
                logger.critical(
                    f"Gateway disconnected for {down:.0f}s (limit {timeout:.0f}s); "
                    "exiting so the container restarts the bot"
                )
                self._terminate()
                return
        except asyncio.CancelledError:
            logger.info("Gateway watchdog stopped")
            raise
