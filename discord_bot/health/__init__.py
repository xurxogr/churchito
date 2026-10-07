"""Self-check, self-repair and self-restart of the bot process."""

from discord_bot.health.checker import HealthChecker
from discord_bot.health.status import BotStatus, build_status
from discord_bot.health.watchdog import GatewayWatchdog

__all__ = ["BotStatus", "GatewayWatchdog", "HealthChecker", "build_status"]
