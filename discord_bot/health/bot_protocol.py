"""What the health modules need from the bot.

The health package is imported by the bot module, so it cannot import the bot
class back. It does not need to: a protocol with the handful of members the
checks read keeps the dependency pointing one way and makes the modules
testable with any object that has those members.
"""

from collections.abc import Mapping, Sequence
from types import ModuleType
from typing import Any, Protocol

import discord
from discord import app_commands
from discord.ext import commands

from discord_bot.common.core.app_settings import AppSettings
from discord_bot.health.watchdog import GatewayWatchdog


class HealthBot(Protocol):
    """Members of the running bot the health package reads."""

    settings: AppSettings
    gateway_watchdog: GatewayWatchdog

    @property
    def guilds(self) -> Sequence[discord.Guild]:
        """Guilds the bot is a member of."""

    @property
    def extensions(self) -> Mapping[str, ModuleType]:
        """Loaded extension modules by import path."""

    @property
    def cogs(self) -> Mapping[str, commands.Cog]:
        """Loaded cogs by qualified name."""

    @property
    def tree(self) -> app_commands.CommandTree[Any]:
        """Application command tree."""

    @property
    def latency(self) -> float:
        """Gateway heartbeat latency in seconds."""

    def is_ready(self) -> bool:
        """Whether the client has received READY."""

    def is_closed(self) -> bool:
        """Whether the client connection was closed."""

    def health_task_alive(self) -> bool | None:
        """Whether the periodic health check task is running, None if disabled."""

    async def load_extension(self, name: str) -> None:
        """Load an extension module by import path."""
