"""User verification cog."""

import asyncio
import logging
from typing import Any, override

import discord
from discord.ext import commands, tasks

from discord_bot.bot import DiscordBot
from discord_bot.common.enums.event_type import EventType
from discord_bot.common.services.cog_config_cache import CogConfigCache
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import BackgroundTasks, GuildScheduler, KeyedLocks, TTLCache
from discord_bot.verification import (
    config_events,
    dm_routing,
    embed_rebuild,
    health,
    member_events,
    screenshot_timer,
    war_state,
    war_sync,
)
from discord_bot.verification.api_client import close_client
from discord_bot.verification.config import COG_NAME, VERIFICATION_CONFIG_SCHEMA
from discord_bot.verification.enums import VerificationType
from discord_bot.verification.formatters import create_panel_embed, format_message
from discord_bot.verification.handlers import (
    handle_accept,
    handle_reject,
    handle_review,
    handle_verification_start,
    show_rejection_select,
    update_mod_message_for_review,
    validate_mod_action,
)
from discord_bot.verification.handlers.welcome_card import close_template_client
from discord_bot.verification.panel import (
    check_verification_message,
    create_verification_message,
    get_mod_channel,
)
from discord_bot.verification.service import VerificationService
from discord_bot.verification.steam_client import close_client as close_steam_client
from discord_bot.verification.views import VerificationPanelView

# Events after which the verification API must re-check which war is live

logger = logging.getLogger(__name__)

# A DM from a user without a pending verification costs a database lookup, a
# scan of every shared guild (one session each) and a reply. Remember the
# negative answer per user for a short while: repeated DMs are dropped from
# memory and the user is not re-told until this expires
_NO_PENDING_DM_TTL_SECONDS = 30.0
_NO_PENDING_DM_MAX_USERS = 1000


class VerificationCog(commands.Cog):
    """Cog for the user verification system."""

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the verification cog.

        Args:
            bot (DiscordBot): Bot instance
        """
        self.bot = bot
        self._pending_dm_verifications: dict[int, tuple[int, int]] = {}
        # Per-guild next-due times, so idle minute ticks read no configuration
        self._schedule = GuildScheduler()
        self._health_check_started = False
        # Timers for screenshot timeout: request_id -> Task
        self._screenshot_timers: dict[int, asyncio.Task[None]] = {}
        # Strong references to fire-and-forget tasks: the event loop only
        # keeps weak references, so untracked tasks can be GC'd before running
        # Fire-and-forget tasks (e.g. immediate auto-rejections on restore):
        # strong references until done, failures logged as they happen
        self._background = BackgroundTasks(logger=logger)
        # Per-guild enabled flag + config, so on_member_update, DM intake and
        # interaction checks do not open a database session per event. The
        # cache is invalidated on config changes, cog toggles, guild removal
        # and after the cog writes config itself (panel IDs)
        self._config_cache = CogConfigCache(database=bot.database, cog_name=COG_NAME)
        # Users recently told they have no pending verification (see on_message)
        self._no_pending_dm_cache: TTLCache[int, bool] = TTLCache(
            ttl_seconds=_NO_PENDING_DM_TTL_SECONDS, max_entries=_NO_PENDING_DM_MAX_USERS
        )
        # User locks to serialize verification starts and DM intake per user
        self._user_locks = KeyedLocks()
        # Per-request locks (keyed by public ID) so two moderators deciding on
        # the same request at once cannot both apply their decision
        self._request_locks = KeyedLocks()
        # Per-guild locks so the health check tick, a config change and a cog
        # toggle cannot recreate the verification panel at the same time
        self._panel_locks = KeyedLocks()

    def get_locked_options(self) -> dict[str, dict[str, Any]]:
        """Get options locked by deployment configuration.

        Returns:
            dict[str, dict[str, Any]]: Map of key -> {locked, reason}
        """
        return {}

    @override
    async def cog_load(self) -> None:
        """Register persistent views and restore state when loading the cog."""
        self.bot.add_view(VerificationPanelView())

        # Re-sync the verification API whenever any guild starts or ends a war,
        # and follow the war state in the guilds that opted in
        self.bot.event_bus.subscribe(event_type=EventType.WAR_STARTED, handler=self._on_war_started)
        self.bot.event_bus.subscribe(event_type=EventType.WAR_ENDED, handler=self._on_war_ended)

        # Restore pending verifications from the database
        await self._restore_pending_verifications()

        # Health check starts after the bot is ready
        if not self._health_check_started:
            self.health_check_loop.start()
            self._health_check_started = True

    async def _restore_pending_verifications(self) -> None:
        """Restore screenshot timers for pending verifications."""
        await screenshot_timer.restore_pending_verifications(cog=self)

    async def _on_war_started(self, data: dict[str, Any]) -> None:
        """Sync the verification API and enable verification where it follows wars.

        Args:
            data (dict[str, Any]): Event payload emitted by the wars cog.
        """
        await war_sync.on_war_changed(cog=self, data=data)
        await war_state.follow_war_state(cog=self, data=data, enabled=True)

    async def _on_war_ended(self, data: dict[str, Any]) -> None:
        """Sync the verification API and disable verification where it follows wars.

        Args:
            data (dict[str, Any]): Event payload emitted by the wars cog.
        """
        await war_sync.on_war_changed(cog=self, data=data)
        await war_state.follow_war_state(cog=self, data=data, enabled=False)

    @override
    async def cog_unload(self) -> None:
        """Stop tasks when unloading the cog."""
        self.bot.event_bus.unsubscribe(
            event_type=EventType.WAR_STARTED, handler=self._on_war_started
        )
        self.bot.event_bus.unsubscribe(event_type=EventType.WAR_ENDED, handler=self._on_war_ended)

        if self._health_check_started:
            self.health_check_loop.cancel()
            self._health_check_started = False

        # Cancel all pending screenshot timers
        for _, task in list(self._screenshot_timers.items()):
            if not task.done():
                task.cancel()
        self._screenshot_timers.clear()

        # Cancel tracked fire-and-forget tasks
        self._background.cancel_all()

        # Release the shared HTTP clients (verification API, Steam, welcome card templates)
        await close_client()
        await close_steam_client()
        await close_template_client()

    # ------------------------------------------------------------------
    # Screenshot timers
    # ------------------------------------------------------------------

    def start_screenshot_timer(
        self,
        request_id: int,
        guild_id: int,
        user_id: int,
        timeout_minutes: int,
    ) -> None:
        """Start timer for screenshot timeout.

        Args:
            request_id (int): Request ID
            guild_id (int): Server ID
            user_id (int): User ID
            timeout_minutes (int): Minutes before auto-rejection
        """
        screenshot_timer.start_screenshot_timer(
            cog=self,
            request_id=request_id,
            guild_id=guild_id,
            user_id=user_id,
            timeout_minutes=timeout_minutes,
        )

    def cancel_screenshot_timer(self, request_id: int) -> bool:
        """Cancel screenshot timer for a request.

        Args:
            request_id (int): Request ID

        Returns:
            bool: True if cancelled, False if it didn't exist
        """
        return screenshot_timer.cancel_screenshot_timer(cog=self, request_id=request_id)

    async def _screenshot_timer_task(
        self,
        request_id: int,
        guild_id: int,
        user_id: int,
        timeout_minutes: int,
    ) -> None:
        """Task that auto-rejects the request after timeout.

        Args:
            request_id (int): Request ID
            guild_id (int): Server ID
            user_id (int): User ID
            timeout_minutes (int): Timeout minutes
        """
        await screenshot_timer.screenshot_timer_task(
            cog=self,
            request_id=request_id,
            guild_id=guild_id,
            user_id=user_id,
            timeout_minutes=timeout_minutes,
        )

    async def _auto_reject_by_timeout(
        self,
        request_id: int,
        guild_id: int,
        user_id: int,
    ) -> None:
        """Automatically reject a request due to screenshot timeout.

        Args:
            request_id (int): Request ID
            guild_id (int): Server ID
            user_id (int): User ID
        """
        await screenshot_timer.auto_reject_by_timeout(
            cog=self, request_id=request_id, guild_id=guild_id, user_id=user_id
        )

    async def _reject_if_awaiting_screenshots(
        self,
        request_id: int,
        guild_id: int,
        user_id: int,
    ) -> None:
        """Reject a request by screenshot timeout if it is still waiting for them.

        Args:
            request_id (int): Request ID
            guild_id (int): Server ID
            user_id (int): User ID
        """
        await screenshot_timer.reject_if_awaiting_screenshots(
            cog=self, request_id=request_id, guild_id=guild_id, user_id=user_id
        )

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Check if the cog is enabled for a guild (cached).

        Args:
            guild_id (int): Guild ID

        Returns:
            bool: True if the cog is enabled
        """
        return (await self._config_cache.get(guild_id)).enabled

    async def on_config_changed(self, guild: discord.Guild, keys: list[str]) -> None:
        """Handle configuration changes from the web dashboard.

        Args:
            guild (discord.Guild): Guild where configuration changed
            keys (list[str]): List of configuration keys that changed
        """
        await config_events.handle_config_changed(cog=self, guild=guild, keys=keys)

    async def on_cog_toggled(self, guild: discord.Guild, enabled: bool) -> None:
        """Handle when the cog is enabled or disabled.

        Args:
            guild (discord.Guild): Guild where state changed
            enabled (bool): True if enabled, False if disabled
        """
        await config_events.handle_cog_toggled(cog=self, guild=guild, enabled=enabled)

    # ------------------------------------------------------------------
    # Health check
    # ------------------------------------------------------------------

    @tasks.loop(minutes=1)
    async def health_check_loop(self) -> None:
        """Periodically verify that verification panels exist.

        Each guild has its own configured interval. This loop runs
        every minute and checks if each guild is ready for its health check.
        """
        await self._run_health_check()

    @health_check_loop.before_loop
    async def before_health_check(self) -> None:
        """Wait for the bot to be ready before starting health check."""
        await self.bot.wait_until_ready()
        # Clean verifications from users who left while the bot was offline
        await self._cleanup_stale_verifications()
        # Initialize trackers for guilds with pending verifications
        await self._initialize_trackers()
        # Execute immediately on startup for all guilds
        await self._run_health_check(force_all=True)

    async def _cleanup_stale_verifications(self) -> None:
        """Cancel verifications from users who left while the bot was offline."""
        await health.cleanup_stale_verifications(cog=self)

    async def _initialize_trackers(self) -> None:
        """Initialize tracker messages for guilds with pending verifications."""
        await health.initialize_trackers(cog=self)

    async def _run_health_check(self, force_all: bool = False) -> None:
        """Run panel health check on guilds that are ready.

        Args:
            force_all (bool): If True, executes for all guilds ignoring intervals
        """
        await health.run_health_check(cog=self, force_all=force_all)

    async def _get_health_check_interval(self, guild_id: int) -> int:
        """Get the configured health check interval for a guild.

        Args:
            guild_id (int): Guild ID

        Returns:
            int: Interval in minutes (0 if disabled, 30 by default)
        """
        return await health.get_health_check_interval(cog=self, guild_id=guild_id)

    async def _rebuild_pending_embeds_for_guild(self, guild: discord.Guild) -> None:
        """Rebuild pending verification embeds for a specific guild.

        Args:
            guild (discord.Guild): Guild where to rebuild embeds
        """
        await embed_rebuild.rebuild_pending_embeds_for_guild(cog=self, guild=guild)

    async def _rebuild_single_embed(
        self,
        guild: discord.Guild,
        channel: discord.TextChannel,
        request: Any,
        config: dict[str, Any],
    ) -> bool:
        """Rebuild a single pending verification embed.

        Args:
            guild (discord.Guild): Guild where the message is
            channel (discord.TextChannel): Moderation channel
            request (VerificationRequest): Verification request
            config (dict[str, Any]): Cog configuration

        Returns:
            bool: True if rebuilt successfully
        """
        return await embed_rebuild.rebuild_single_embed(
            cog=self, guild=guild, channel=channel, request=request, config=config
        )

    # ------------------------------------------------------------------
    # Helpers used by the handlers and the panel
    # ------------------------------------------------------------------

    async def _get_all_config(
        self,
        guild_id: int,
        config_service: ConfigService | None = None,
    ) -> dict[str, Any]:
        """Get all cog configuration for a guild.

        With a config_service the read goes through that session (fresh, for
        callers that write in the same transaction); without one it is served
        from the per-guild cache.

        Args:
            guild_id (int): Guild ID
            config_service (ConfigService | None): Existing service to reuse session

        Returns:
            dict[str, Any]: Dictionary with all configuration
        """
        if config_service:
            return await config_service.get_all_config(guild_id=guild_id, cog_name=COG_NAME)
        return (await self._config_cache.get(guild_id)).config

    def _format_message(self, template: str | None = None, **kwargs: str | None) -> str:
        """Replace placeholders in a message.

        Args:
            template (str | None): Message template
            **kwargs: Placeholders to replace (e.g.: username="John", status="Pending")

        Returns:
            str: Formatted message
        """
        return format_message(template, **kwargs)

    def _create_panel_embed(self, text: str) -> discord.Embed:
        """Create an embed for the verification panel.

        Args:
            text (str): Message text that may contain image URLs

        Returns:
            discord.Embed: Embed with formatted message
        """
        return create_panel_embed(text)

    def _get_mod_channel(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
    ) -> discord.TextChannel | None:
        """Get moderation channel if configured and accessible.

        Args:
            guild (discord.Guild): Guild
            config (dict[str, Any]): Cog configuration

        Returns:
            discord.TextChannel | None: Moderation channel or None if not available
        """
        return get_mod_channel(guild=guild, config=config, bot_user=self.bot.user)

    async def _check_verification_message(
        self,
        guild: discord.Guild,
        recreate: bool = False,
    ) -> None:
        """Verify and restore verification panel for a guild.

        Args:
            guild (discord.Guild): Guild to verify
            recreate (bool): If True, deletes existing panel and recreates it
        """
        # A config change resets the schedule, so the health check becomes
        # due while the recreate may still be running: both read the same
        # panel ID and the second one would post a duplicate panel
        async with self._panel_locks.acquire(guild.id):
            await check_verification_message(cog=self, guild=guild, recreate=recreate)

    async def _create_verification_message(
        self,
        guild: discord.Guild,
        channel: discord.TextChannel,
        config: dict[str, Any],
    ) -> None:
        """Create verification panel in a channel.

        Args:
            guild (discord.Guild): Panel guild
            channel (discord.TextChannel): Channel where to create
            config (dict[str, Any]): Cog configuration
        """
        await create_verification_message(cog=self, guild=guild, channel=channel, config=config)

    async def _update_mod_message_for_review(
        self,
        channel: discord.TextChannel,
        request: Any,
        verification_service: VerificationService,
        config: dict[str, Any],
    ) -> None:
        """Update moderation message when screenshots are received.

        Args:
            channel (discord.TextChannel): Moderation channel
            request (VerificationRequest): Verification request
            verification_service (VerificationService): Verification service
            config (dict[str, Any]): Cog configuration
        """
        await update_mod_message_for_review(
            cog=self,
            channel=channel,
            request=request,
            verification_service=verification_service,
            config=config,
        )

    async def _validate_mod_action(
        self,
        interaction: discord.Interaction,
        public_id: str,
        session: Any,
    ) -> Any:
        """Validate and prepare context for moderation actions.

        Args:
            interaction (discord.Interaction): Moderator interaction
            public_id (str): Public request ID (NanoID)
            session (AsyncSession): Database session

        Returns:
            ModActionContext | None: Validated context or None if failed
        """
        return await validate_mod_action(
            cog=self,
            interaction=interaction,
            public_id=public_id,
            session=session,
        )

    # ------------------------------------------------------------------
    # User flow: start, DM intake and moderator decisions
    # ------------------------------------------------------------------

    async def handle_verification_start(
        self, interaction: discord.Interaction, verification_type: VerificationType
    ) -> None:
        """Handle verification start when user clicks a button.

        Args:
            interaction (discord.Interaction): User interaction
            verification_type (VerificationType): Verification type
        """
        await handle_verification_start(
            cog=self, interaction=interaction, verification_type=verification_type
        )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Handle DM messages with screenshots.

        Args:
            message (discord.Message): Received message
        """
        if message.guild is not None:
            return
        if message.author.bot:
            return

        # Serialize per user: screenshots and the Steam URL may arrive as two
        # DMs almost at once, and each handler decides on the request state it
        # loaded, so overlapping ones would both see the other item missing
        # and neither would complete the submission
        async with self._user_locks.acquire(message.author.id):
            await self._handle_dm(message)

    async def _handle_dm(self, message: discord.Message) -> None:
        """Route a DM to the pending verification of its author, if any.

        Args:
            message (discord.Message): Received DM
        """
        await dm_routing.handle_dm(cog=self, message=message)

    async def _get_pending_verification(self, user_id: int) -> tuple[int, int] | None:
        """Get pending verification for a user (memory first, then database).

        Args:
            user_id (int): User ID

        Returns:
            tuple[int, int] | None: (guild_id, request_id) or None if no pending
        """
        return await dm_routing.get_pending_verification(cog=self, user_id=user_id)

    async def _respond_no_pending_verification(self, message: discord.Message) -> None:
        """Respond when user sends a DM without active verification.

        Args:
            message (discord.Message): Received message
        """
        await dm_routing.respond_no_pending_verification(cog=self, message=message)

    async def handle_accept(self, interaction: discord.Interaction, public_id: str) -> None:
        """Handle verification approval.

        Args:
            interaction (discord.Interaction): Moderator interaction
            public_id (str): Public request ID (NanoID)
        """
        await handle_accept(cog=self, interaction=interaction, public_id=public_id)

    async def show_rejection_select(self, interaction: discord.Interaction, public_id: str) -> None:
        """Show rejection reason selector.

        Args:
            interaction (discord.Interaction): Moderator interaction
            public_id (str): Public request ID (NanoID)
        """
        await show_rejection_select(cog=self, interaction=interaction, public_id=public_id)

    async def handle_reject(
        self, interaction: discord.Interaction, public_id: str, reason: str
    ) -> None:
        """Handle verification rejection.

        Args:
            interaction (discord.Interaction): Moderator interaction
            public_id (str): Public request ID (NanoID)
            reason (str): Rejection reason
        """
        await handle_reject(cog=self, interaction=interaction, public_id=public_id, reason=reason)

    async def handle_review(self, interaction: discord.Interaction, public_id: str) -> None:
        """Handle auto-rejected verification review.

        Args:
            interaction (discord.Interaction): Moderator interaction
            public_id (str): Public request ID (NanoID)
        """
        await handle_review(cog=self, interaction=interaction, public_id=public_id)

    # ------------------------------------------------------------------
    # Gateway listeners
    # ------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        """Cancel pending verifications when a user leaves.

        Args:
            member (discord.Member): Member who left
        """
        await member_events.cancel_verification_on_leave(cog=self, member=member)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        """Post the welcome card once a member's roles complete the required set.

        Args:
            before (discord.Member): Member state before the update
            after (discord.Member): Member state after the update
        """
        await member_events.post_welcome_card_on_roles_change(cog=self, before=before, after=after)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop cached per-guild state when the bot leaves a guild.

        Args:
            guild (discord.Guild): Guild the bot left.
        """
        self._schedule.reset(guild.id)
        self._config_cache.invalidate(guild.id)
        self._pending_dm_verifications = {
            user_id: pending
            for user_id, pending in self._pending_dm_verifications.items()
            if pending[0] != guild.id
        }

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Handle moderation button interactions with dynamic IDs.

        The accept/reject buttons have dynamic custom_ids like
        'verification:accept:123' that include the request_id. This listener
        is the only handler for these buttons (they don't have callbacks in the view),
        which allows them to work even after restarting the bot.

        Args:
            interaction (discord.Interaction): Received interaction
        """
        if interaction.type != discord.InteractionType.component:
            return

        custom_id: str = str(interaction.data.get("custom_id", "") if interaction.data else "")

        # Handle accept button: verification:accept:{public_id}
        if custom_id.startswith("verification:accept:"):
            public_id = custom_id.split(":")[2]
            await self.handle_accept(interaction=interaction, public_id=public_id)
            return

        # Handle reject button: verification:reject:{public_id}
        if custom_id.startswith("verification:reject:"):
            public_id = custom_id.split(":")[2]
            await self.show_rejection_select(interaction=interaction, public_id=public_id)
            return

        # Handle auto-reject review button: verification:review:{public_id}
        if custom_id.startswith("verification:review:"):
            public_id = custom_id.split(":")[2]
            await self.handle_review(interaction=interaction, public_id=public_id)
            return


async def setup(bot: DiscordBot) -> None:
    """Load the verification cog.

    Args:
        bot (DiscordBot): Bot instance
    """
    get_config_schema_service().register_schema(VERIFICATION_CONFIG_SCHEMA)
    await bot.add_cog(VerificationCog(bot))


async def teardown(bot: DiscordBot) -> None:
    """Unload the verification cog.

    Args:
        bot (DiscordBot): Bot instance
    """
    get_config_schema_service().unregister_schema("verification")
