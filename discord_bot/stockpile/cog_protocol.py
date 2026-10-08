"""What the stockpile handlers need from the cog.

The cog imports the handler modules, so they cannot import the cog class
back. They do not need to: a protocol with the handful of members the handlers
read keeps the dependency pointing one way and lets the handlers be exercised
with any object that has those members.
"""

from typing import Any, Protocol

import discord

from discord_bot.bot import DiscordBot
from discord_bot.common.services.cog_config_cache import CogConfigCache
from discord_bot.common.utils.keyed_locks import KeyedLocks
from discord_bot.common.utils.ttl_cache import TTLCache
from discord_bot.stockpile.service import StockpileNameRow


class StockpileCogHandlers(Protocol):
    """Members of the stockpile cog the handlers, autocompletes and pinned board use."""

    bot: DiscordBot
    _config_cache: CogConfigCache
    _creation_locks: KeyedLocks
    _pinned_locks: KeyedLocks
    _name_rows: TTLCache[int, list[StockpileNameRow]]

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Whether the cog is enabled for a guild."""

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Load the cog configuration for a guild."""

    async def _check_channel(
        self,
        interaction: discord.Interaction,
        config: dict[str, Any],
    ) -> bool:
        """Whether the command runs in the configured channel (answers otherwise)."""

    async def _update_pinned_message(self, guild: discord.Guild) -> None:
        """Refresh the pinned stockpile board of a guild."""
