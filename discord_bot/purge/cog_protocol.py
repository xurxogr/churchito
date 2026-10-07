"""What the purge execution modules need from the cog.

The cog imports the execution and phase modules, so they cannot import the cog
class back. They do not need to: a protocol with the handful of members they
read keeps the dependency pointing one way and lets them be exercised with any
object that has those members.
"""

from collections.abc import Sequence
from typing import Any, Protocol

import discord

from discord_bot.bot import DiscordBot
from discord_bot.purge.models import PurgeRecord


class PurgeCogHandlers(Protocol):
    """Members of the purge cog the execution and phase modules use."""

    bot: DiscordBot

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Load the full cog configuration for a guild."""

    async def _send_log(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
        public_id: str,
        message: str,
        audit_level_required: int = 0,
    ) -> None:
        """Send a message to the configured log channel."""

    def _maybe_schedule_mod_message_deletion(
        self,
        record: PurgeRecord,
        config: dict[str, Any],
    ) -> None:
        """Schedule moderation message deletion if retention is configured."""

    async def _update_mod_message(
        self,
        guild: discord.Guild,
        record: PurgeRecord,
        config: dict[str, Any],
        remove_view: bool = False,
        execution_logs: Sequence[str] | None = None,
    ) -> None:
        """Update the moderation message for a purge."""
