"""What the roles modules need from the cog.

The cog imports the reaction, notification, autocomplete and handler
modules, so they cannot import the cog class back. They do not need to: a
protocol with the members they read keeps the dependency pointing one way
and lets them be exercised with any object that has those members.
"""

from typing import Any, Protocol

from discord_bot.bot import DiscordBot
from discord_bot.common.utils import KeyedLocks, TTLCache


class RolesCogHandlers(Protocol):
    """Members of the roles cog the roles modules use."""

    bot: DiscordBot
    # Per-user lock so two reactions from the same user are processed in order
    _user_locks: KeyedLocks
    # Posted panel messages per guild, for the reaction hot path
    _panel_messages_cache: TTLCache[int, frozenset[tuple[int, int]]]

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Load the full cog configuration for a guild."""

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Whether the cog is enabled in a guild (cached)."""

    def invalidate_panel_cache(self, guild_id: int) -> None:
        """Drop the cached set of posted panel messages for a guild."""
