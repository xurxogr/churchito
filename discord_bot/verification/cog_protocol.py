"""What the verification handlers need from the cog.

The cog imports the handler modules, so they cannot import the cog class
back. They do not need to: a protocol with the handful of members the handlers
read keeps the dependency pointing one way and lets the handlers be exercised
with any object that has those members.
"""

import asyncio
from typing import Any, Protocol

import discord

from discord_bot.bot import DiscordBot
from discord_bot.common.services.cog_config_cache import CogConfigCache
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import BackgroundTasks, GuildScheduler, KeyedLocks, TTLCache


class VerificationCogHandlers(Protocol):
    """Members of the verification cog the handlers and panel use."""

    bot: DiscordBot
    _config_cache: CogConfigCache
    _pending_dm_verifications: dict[int, tuple[int, int]]
    _user_locks: KeyedLocks
    _request_locks: KeyedLocks
    _panel_locks: KeyedLocks
    _schedule: GuildScheduler
    _screenshot_timers: dict[int, asyncio.Task[None]]
    _background: BackgroundTasks
    _no_pending_dm_cache: TTLCache[int, bool]

    def start_screenshot_timer(
        self,
        request_id: int,
        guild_id: int,
        user_id: int,
        timeout_minutes: int,
    ) -> None:
        """Start the screenshot timeout timer for a request."""

    def cancel_screenshot_timer(self, request_id: int) -> bool:
        """Cancel the screenshot timeout timer for a request."""

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Whether the cog is enabled for a guild."""

    async def _get_all_config(
        self,
        guild_id: int,
        config_service: ConfigService | None = None,
    ) -> dict[str, Any]:
        """Load the full cog configuration for a guild."""

    def _get_mod_channel(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
    ) -> discord.TextChannel | None:
        """Resolve the configured moderation channel."""

    async def _create_verification_message(
        self,
        guild: discord.Guild,
        channel: discord.TextChannel,
        config: dict[str, Any],
    ) -> None:
        """Create the verification panel in a channel."""

    async def _check_verification_message(
        self, guild: discord.Guild, recreate: bool = False
    ) -> None:
        """Verify and restore the verification panel of a guild."""

    async def _rebuild_pending_embeds_for_guild(self, guild: discord.Guild) -> None:
        """Rebuild the pending moderation embeds of a guild."""

    async def _get_health_check_interval(self, guild_id: int) -> int:
        """Configured health check interval of a guild, in minutes (0 = disabled)."""

    async def _auto_reject_by_timeout(self, request_id: int, guild_id: int, user_id: int) -> None:
        """Reject a request whose screenshot timeout elapsed."""

    async def _get_pending_verification(self, user_id: int) -> tuple[int, int] | None:
        """Pending (guild_id, request_id) of a user, if any."""
