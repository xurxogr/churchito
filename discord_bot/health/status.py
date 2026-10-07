"""Snapshot of the bot's vitals for the ``/health`` endpoint.

Docker only looks at the status code, an operator reads the body. Both come
from the same snapshot so they never disagree about what is wrong.
"""

import math
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict

from discord_bot.common.core.settings.health import DEFAULT_GATEWAY_TIMEOUT_MINUTES

if TYPE_CHECKING:
    from discord_bot.bot import DiscordBot


class BotStatus(BaseModel):
    """What the health endpoint reports."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "error"]
    gateway: Literal["connected", "disconnected", "closed"]
    disconnected_for_seconds: int | None
    latency_ms: int | None
    guilds: int
    health_check: Literal["disabled", "running", "stopped"]
    problems: list[str]


def build_status(*, bot: "DiscordBot") -> BotStatus:
    """Inspect the running bot.

    Args:
        bot (DiscordBot): Bot to inspect.

    Returns:
        BotStatus: Snapshot with ``status`` set to ``error`` when any problem was found.
    """
    problems: list[str] = []
    health = bot.settings.health

    down = bot.gateway_watchdog.down_for()
    if bot.is_closed():
        gateway: Literal["connected", "disconnected", "closed"] = "closed"
        problems.append("bot connection closed")
    elif down is None:
        gateway = "connected"
    else:
        gateway = "disconnected"
        limit = health.gateway_timeout_seconds
        if not health.watchdog_enabled:
            limit = float(DEFAULT_GATEWAY_TIMEOUT_MINUTES * 60)
        if down >= limit:
            problems.append(f"gateway disconnected for {down:.0f}s")

    alive = bot.health_task_alive()
    if alive is None:
        health_check: Literal["disabled", "running", "stopped"] = "disabled"
    elif alive:
        health_check = "running"
    else:
        health_check = "stopped"
        problems.append("health check task is not running")

    return BotStatus(
        status="ok" if not problems else "error",
        gateway=gateway,
        disconnected_for_seconds=None if down is None else int(down),
        latency_ms=_latency_ms(bot.latency),
        guilds=len(bot.guilds),
        health_check=health_check,
        problems=problems,
    )


def _latency_ms(latency: float) -> int | None:
    """Convert discord.py's latency to whole milliseconds.

    Args:
        latency (float): Seconds; nan before a websocket exists, inf before the first ack.

    Returns:
        int | None: Milliseconds, None when the value is not a real number.
    """
    if math.isnan(latency) or math.isinf(latency):
        return None
    return int(latency * 1000)
