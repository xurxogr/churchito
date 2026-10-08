"""What the purge modules need from the cog.

The cog imports the creation, moderation, messaging, scheduler and execution
modules, so they cannot import the cog class back. They do not need to: a
protocol with the members they read keeps the dependency pointing one way and
lets them be exercised with any object that has those members.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

import discord
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.bot import DiscordBot
from discord_bot.common.utils import KeyedLocks
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.service import PurgeService


class PurgeCogHandlers(Protocol):
    """Members of the purge cog the purge modules use."""

    bot: DiscordBot
    # In-memory purge tracking: {guild_id: (purge_id, deadline)}
    _active_purges: dict[int, tuple[int, datetime | None]]
    _authorized_purges: dict[int, tuple[int, datetime]]
    _cancel_pending_purges: dict[int, tuple[int, datetime]]
    # Messages scheduled for deletion: {(channel_id, message_id): delete_at}
    _pending_deletions: dict[tuple[int, int], datetime]
    _creation_locks: KeyedLocks
    _vote_locks: KeyedLocks

    def _is_test_mode_enabled(self, config: dict[str, Any]) -> bool:
        """Whether test mode is enabled for the guild and allowed by the deployment."""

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

    async def _send_user_message(
        self,
        guild: discord.Guild,
        record: PurgeRecord,
        config: dict[str, Any],
        session: AsyncSession,
    ) -> None:
        """Post the announcement with the confirmation button to the user channel."""

    async def _authorize_purge(
        self,
        guild: discord.Guild,
        record: PurgeRecord,
        config: dict[str, Any],
        purge_service: PurgeService,
        session: AsyncSession,
    ) -> PurgeRecord | None:
        """Transition a purge to AUTHORIZED and announce it to the users."""

    async def _execute_purge(self, guild_id: int, purge_id: int) -> None:
        """Execute an authorized purge."""
