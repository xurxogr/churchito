"""What the wars handlers need from the cog.

The cog imports the handler modules, so they cannot import the cog class
back. A protocol with the members the handlers read keeps the dependency
pointing one way and lets the handlers run against any object with those
members in tests.
"""

from typing import Any, Protocol

from discord_bot.bot import DiscordBot
from discord_bot.common.utils.keyed_locks import KeyedLocks


class WarsCogHandlers(Protocol):
    """Members of the wars cog the command handlers use."""

    bot: DiscordBot
    _guild_locks: KeyedLocks

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Whether the cog is enabled for a guild."""

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Load the cog configuration for a guild."""
