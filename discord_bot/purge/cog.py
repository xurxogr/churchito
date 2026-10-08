"""Purge cog for member activity management.

The cog keeps the per-guild command registration, the lifecycle hooks, the
button dispatch and the in-memory purge tracking; the purge flow lives in
the sibling modules (``creation``, ``moderation``, ``confirmation``,
``messaging``, ``scheduler`` and ``execution``), which receive the cog
through the ``PurgeCogHandlers`` protocol.
"""

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Any, override

import discord
from discord import app_commands
from discord.ext import commands, tasks
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.bot import DiscordBot
from discord_bot.common.cogs import GuildCommandCog
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.utils import KeyedLocks, choose_command_name
from discord_bot.purge import confirmation, creation, messaging, moderation, scheduler
from discord_bot.purge.config import COG_NAME, PURGE_CONFIG_SCHEMA
from discord_bot.purge.enums import ConfigKey, PurgeType
from discord_bot.purge.execution import execute_purge
from discord_bot.purge.guild_config import get_available_purge_types, get_purge_display_name
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.service import PurgeService
from discord_bot.purge.settings import get_purge_settings

logger = logging.getLogger(__name__)

# Button custom_id prefixes: "purge:<action>:<public_id>"
_AUTHORIZE_PREFIX = "purge:authorize:"
_CANCEL_PREFIX = "purge:cancel:"
_CONFIRM_PREFIX = "purge:confirm:"


class PurgeCog(GuildCommandCog):
    """Cog for member purge management."""

    command_registration_keys = frozenset(
        {
            # Common keys
            ConfigKey.MOD_CHANNEL,
            ConfigKey.USER_CHANNEL,
            # War purge keys
            ConfigKey.WAR_COMMAND_NAME,
            ConfigKey.WAR_ADMIN_ROLES,
            ConfigKey.WAR_AFFECTED_ROLES,
            # Global purge keys
            ConfigKey.GLOBAL_COMMAND_NAME,
            ConfigKey.GLOBAL_ADMIN_ROLES,
        }
    )

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the cog.

        Args:
            bot (DiscordBot): Discord bot instance.
        """
        super().__init__(bot=bot, cog_name=COG_NAME, label="purge")
        # Track active purges in memory: {guild_id: (purge_id, expires_at)}
        self._active_purges: dict[int, tuple[int, datetime | None]] = {}
        # Track authorized purges for execution: {guild_id: (purge_id, scheduled_for)}
        self._authorized_purges: dict[int, tuple[int, datetime]] = {}
        # Track cancel_pending purges: {guild_id: (purge_id, expires_at)}
        self._cancel_pending_purges: dict[int, tuple[int, datetime]] = {}
        # Track messages scheduled for deletion: {(channel_id, message_id): delete_at}
        self._pending_deletions: dict[tuple[int, int], datetime] = {}
        # Per-guild locks so overlapping purge commands cannot both create a purge
        self._creation_locks = KeyedLocks()
        # Per-record locks so authorize/cancel/confirm clicks are serialized
        self._vote_locks = KeyedLocks()
        # Cog-level settings (from env/json, not editable via web)
        self._cog_settings = get_purge_settings()
        logger.info("PurgeCog initialized")

    @staticmethod
    def get_config_schema() -> CogConfigSchema:
        """Get the cog configuration schema.

        Returns:
            CogConfigSchema: Configuration schema.
        """
        return PURGE_CONFIG_SCHEMA

    @override
    def get_locked_options(self) -> dict[str, dict[str, Any]]:
        """Get options locked by deployment configuration.

        Locked options appear disabled in the web UI.

        Returns:
            dict[str, dict[str, Any]]: Map of key -> {locked, reason}
        """
        locked: dict[str, dict[str, Any]] = {}

        if not self._cog_settings.test_mode_allowed:
            locked[ConfigKey.TEST_MODE] = {
                "locked": True,
                "reason": "Disabled by the system administrator",
            }

        return locked

    # =========================================================================
    # Config helpers
    # =========================================================================

    def _is_test_mode_enabled(self, config: dict[str, Any]) -> bool:
        """Check if test mode is enabled.

        Checks both the guild configuration and deployment settings.

        Args:
            config (dict[str, Any]): Guild configuration.

        Returns:
            bool: True if test mode is enabled and allowed.
        """
        # If deployment doesn't allow test_mode, always return False
        if not self._cog_settings.test_mode_allowed:
            return False
        enabled: bool = config.get(ConfigKey.TEST_MODE, False)
        return enabled

    def _get_available_purge_types(self, config: dict[str, Any]) -> dict[str, bool]:
        """Check which purge types have complete configuration.

        Args:
            config (dict[str, Any]): Configuration dictionary.

        Returns:
            dict[str, bool]: Availability per type ("war" and "global").
        """
        return get_available_purge_types(config)

    def _get_purge_display_name(self, config: dict[str, Any], purge_type: PurgeType) -> str:
        """Get the display name for a purge type.

        Args:
            config (dict[str, Any]): Cog configuration.
            purge_type (PurgeType): Purge type.

        Returns:
            str: Display name.
        """
        return get_purge_display_name(config=config, purge_type=purge_type)

    # =========================================================================
    # Logging helpers
    # =========================================================================

    async def _send_log(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
        public_id: str,
        message: str,
        audit_level_required: int = 0,
    ) -> None:
        """Send message to log channel if configured.

        Args:
            guild (discord.Guild): Guild where to send the log.
            config (dict[str, Any]): Cog configuration.
            public_id (str): Public ID of the purge for prefix (NanoID).
            message (str): Message to send (already formatted).
            audit_level_required (int): Minimum audit level to send.
        """
        current_audit = config.get(ConfigKey.AUDIT_LEVEL, 0)
        if current_audit < audit_level_required:
            return

        channel_id = config.get(ConfigKey.LOG_CHANNEL)
        if not channel_id:
            return

        try:
            channel = guild.get_channel(int(channel_id))
            if channel and isinstance(channel, discord.TextChannel):
                await channel.send(f"[#{public_id}] {message}")
        except (ValueError, TypeError) as e:
            logger.warning(f"[{guild.name}] Error with purge log channel: {e}")
        except discord.HTTPException as e:
            logger.warning(f"[{guild.name}] Error sending purge log: {e}")

    # =========================================================================
    # Dynamic command registration
    # =========================================================================

    @override
    async def _register_guild_commands(self, guild: discord.Guild) -> None:
        """Register commands for a guild based on its configuration.

        Only registers commands if the cog is enabled AND essential
        configuration is complete for each type.

        Args:
            guild (discord.Guild): Discord guild.
        """
        config = await self._config_if_enabled(guild)
        if config is None:
            return

        available_types = self._get_available_purge_types(config)

        if not any(available_types.values()):
            logger.debug(f"[{guild.name}] No purge type configured, not registering commands")
            if guild.id in self._registered_commands:
                await self._unregister_guild_commands(guild)
            return

        if guild.id not in self._registered_commands:
            self._registered_commands[guild.id] = {}

        await self._register_purge_command(
            guild=guild,
            config=config,
            purge_type=PurgeType.WAR_END,
            available=available_types["war"],
        )
        await self._register_purge_command(
            guild=guild,
            config=config,
            purge_type=PurgeType.GLOBAL,
            available=available_types["global"],
        )

    async def _register_purge_command(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
        purge_type: PurgeType,
        available: bool,
    ) -> None:
        """Register or update a purge command.

        Args:
            guild (discord.Guild): Discord guild.
            config (dict[str, Any]): Cog configuration.
            purge_type (PurgeType): Purge type (WAR_END or GLOBAL).
            available (bool): If the configuration is complete.
        """
        # Configuration per purge type
        type_config = {
            PurgeType.WAR_END: {
                "key": "war",
                "name_config": ConfigKey.WAR_COMMAND_NAME,
                "default_name": "purge_war",
                "description": "Starts a war end purge",
            },
            PurgeType.GLOBAL: {
                "key": "global",
                "name_config": ConfigKey.GLOBAL_COMMAND_NAME,
                "default_name": "purge_global",
                "description": "Starts a global purge",
            },
        }

        cfg = type_config[purge_type]
        command_key = cfg["key"]
        old_command_name = self._registered_commands.get(guild.id, {}).get(command_key)

        # If not available, remove existing command
        if not available:
            if old_command_name:
                self.bot.tree.remove_command(old_command_name, guild=guild)
                del self._registered_commands[guild.id][command_key]
                logger.info(f"[{guild.name}] Command '/{old_command_name}' removed")
            return

        command_name = choose_command_name(
            tree=self.bot.tree,
            guild=guild,
            configured=config.get(cfg["name_config"]),
            default=cfg["default_name"],
            current=old_command_name,
        )
        # Nothing registrable, or already registered under this name
        if command_name is None or command_name == old_command_name:
            return

        @app_commands.command(name=command_name, description=cfg["description"])
        @app_commands.describe(hours="Number of hours until purge execution")
        async def purge_command(
            interaction: discord.Interaction,
            hours: app_commands.Range[int, 1, 720],
            _purge_type: PurgeType = purge_type,
        ) -> None:
            await self._handle_purge(interaction=interaction, hours=hours, purge_type=_purge_type)

        # Swap the old command only once the new one exists
        if old_command_name:
            self.bot.tree.remove_command(old_command_name, guild=guild)
            logger.info(f"[{guild.name}] Command '/{old_command_name}' removed")

        self.bot.tree.add_command(purge_command, guild=guild)
        self._registered_commands[guild.id][command_key] = command_name
        logger.info(f"[{guild.name}] Command '/{command_name}' registered")

    # =========================================================================
    # Command and button handlers (delegated to the purge modules)
    # =========================================================================

    async def _handle_purge(
        self,
        interaction: discord.Interaction,
        hours: int,
        purge_type: PurgeType,
    ) -> None:
        """Handle the purge command (unified for all types).

        Args:
            interaction (discord.Interaction): Discord interaction.
            hours (int): Number of hours until execution.
            purge_type (PurgeType): Type of purge to start.
        """
        await creation.handle_purge(
            cog=self, interaction=interaction, hours=hours, purge_type=purge_type
        )

    async def _handle_authorize(self, interaction: discord.Interaction, public_id: str) -> None:
        """Handle purge authorization.

        Args:
            interaction (discord.Interaction): Button interaction.
            public_id (str): Public ID of the purge record (NanoID).
        """
        await moderation.handle_authorize(cog=self, interaction=interaction, public_id=public_id)

    async def _handle_cancel(self, interaction: discord.Interaction, public_id: str) -> None:
        """Handle purge cancellation vote.

        Args:
            interaction (discord.Interaction): Button interaction.
            public_id (str): Public ID of the purge record (NanoID).
        """
        await moderation.handle_cancel(cog=self, interaction=interaction, public_id=public_id)

    async def _handle_confirm(self, interaction: discord.Interaction, public_id: str) -> None:
        """Handle user stay confirmation.

        Args:
            interaction (discord.Interaction): Button interaction.
            public_id (str): Public ID of the purge record (NanoID).
        """
        await confirmation.handle_confirm(cog=self, interaction=interaction, public_id=public_id)

    # =========================================================================
    # Message helpers (delegated to the messaging module)
    # =========================================================================

    def _maybe_schedule_mod_message_deletion(
        self,
        record: PurgeRecord,
        config: dict[str, Any],
    ) -> None:
        """Schedule moderation message deletion if retention is configured.

        Args:
            record (PurgeRecord): Purge record.
            config (dict[str, Any]): Cog configuration.
        """
        retention = config.get(ConfigKey.MOD_MESSAGE_RETENTION, 0)
        if retention > 0 and record.mod_channel_id and record.mod_message_id:
            self._schedule_message_deletion(
                channel_id=record.mod_channel_id,
                message_id=record.mod_message_id,
                retention_minutes=retention,
            )

    async def _authorize_purge(
        self,
        guild: discord.Guild,
        record: PurgeRecord,
        config: dict[str, Any],
        purge_service: PurgeService,
        session: AsyncSession,
    ) -> PurgeRecord | None:
        """Transition a purge to AUTHORIZED status.

        Args:
            guild (discord.Guild): Discord guild.
            record (PurgeRecord): Purge record.
            config (dict[str, Any]): Cog configuration.
            purge_service (PurgeService): Purge service.
            session (AsyncSession): Database session.

        Returns:
            PurgeRecord | None: Updated record or None if failed.
        """
        return await messaging.authorize_purge(
            cog=self,
            guild=guild,
            record=record,
            config=config,
            purge_service=purge_service,
            session=session,
        )

    async def _update_mod_message(
        self,
        guild: discord.Guild,
        record: PurgeRecord,
        config: dict[str, Any],
        remove_view: bool = False,
        execution_logs: Sequence[str] | None = None,
    ) -> None:
        """Update the moderation message.

        Args:
            guild (discord.Guild): Guild.
            record (PurgeRecord): Purge record.
            config (dict[str, Any]): Configuration.
            remove_view (bool): If True, removes the buttons.
            execution_logs (Sequence[str] | None): Execution logs to add.
        """
        await messaging.update_mod_message(
            guild=guild,
            record=record,
            config=config,
            remove_view=remove_view,
            execution_logs=execution_logs,
        )

    async def _send_user_message(
        self,
        guild: discord.Guild,
        record: PurgeRecord,
        config: dict[str, Any],
        session: AsyncSession,
    ) -> None:
        """Send message to user channel.

        Args:
            guild (discord.Guild): Guild.
            record (PurgeRecord): Purge record.
            config (dict[str, Any]): Configuration.
            session (AsyncSession): Database session.
        """
        await messaging.send_user_message(
            guild=guild, record=record, config=config, session=session
        )

    # =========================================================================
    # Lifecycle and scheduled checks (delegated to the scheduler module)
    # =========================================================================

    @override
    async def cog_unload(self) -> None:
        """Stop the expiration loop before dropping this instance's commands."""
        self.expiration_check_loop.cancel()
        await super().cog_unload()

    @override
    async def _start(self) -> None:
        """Register purge commands, restore active purges and start the expiration loop."""
        await super()._start()

        await self._restore_active_purges()
        await self._check_expired_purges()

        if not self.expiration_check_loop.is_running():
            self.expiration_check_loop.start()

    async def _restore_active_purges(self) -> None:
        """Restore pending and authorized purges from database on startup."""
        await scheduler.restore_active_purges(cog=self)

    def _schedule_message_deletion(
        self, channel_id: int, message_id: int, retention_minutes: int
    ) -> None:
        """Schedule message deletion.

        Args:
            channel_id (int): Channel ID.
            message_id (int): Message ID.
            retention_minutes (int): Minutes until deletion. 0 = don't delete.
        """
        scheduler.schedule_message_deletion(
            cog=self,
            channel_id=channel_id,
            message_id=message_id,
            retention_minutes=retention_minutes,
        )

    async def _check_pending_deletions(self) -> None:
        """Check and delete messages that have passed their retention time."""
        await scheduler.check_pending_deletions(cog=self)

    async def _check_expired_purges(self) -> None:
        """Check and expire pending purges that have passed their time limit."""
        await scheduler.check_expired_purges(cog=self)

    async def _check_cancel_pending_expired(self) -> None:
        """Check and revert CANCEL_PENDING purges that have expired to AUTHORIZED."""
        await scheduler.check_cancel_pending_expired(cog=self)

    async def _check_ready_purges(self) -> None:
        """Check and execute authorized purges that have reached their execution time."""
        await scheduler.check_ready_purges(cog=self)

    async def _execute_purge(self, guild_id: int, purge_id: int) -> None:
        """Execute a purge.

        Args:
            guild_id (int): Guild ID.
            purge_id (int): Purge ID.
        """
        await execute_purge(cog=self, guild_id=guild_id, purge_id=purge_id)

    @tasks.loop(minutes=1)
    async def expiration_check_loop(self) -> None:
        """Loop that checks expired purges, executions and pending messages."""
        await self._check_expired_purges()
        await self._check_cancel_pending_expired()
        await self._check_ready_purges()
        await self._check_pending_deletions()

    @expiration_check_loop.before_loop
    async def before_expiration_check(self) -> None:
        """Wait for the bot to be ready before starting the loop."""
        await self.bot.wait_until_ready()

    # =========================================================================
    # Event listeners
    # =========================================================================

    @override
    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop guild commands, cached config and in-memory purge state.

        Args:
            guild (discord.Guild): Guild the bot left.
        """
        await super().on_guild_remove(guild)
        self._active_purges.pop(guild.id, None)
        self._authorized_purges.pop(guild.id, None)
        self._cancel_pending_purges.pop(guild.id, None)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Handle button interactions with dynamic IDs.

        Buttons have custom_ids like 'purge:authorize:<public_id>' that
        include the purge public ID, so they keep working after a restart.

        Args:
            interaction (discord.Interaction): Received interaction.
        """
        if interaction.type != discord.InteractionType.component:
            return

        custom_id: str = str(interaction.data.get("custom_id", "") if interaction.data else "")

        if custom_id.startswith(_AUTHORIZE_PREFIX):
            await self._handle_authorize(
                interaction=interaction, public_id=custom_id.removeprefix(_AUTHORIZE_PREFIX)
            )
        elif custom_id.startswith(_CANCEL_PREFIX):
            await self._handle_cancel(
                interaction=interaction, public_id=custom_id.removeprefix(_CANCEL_PREFIX)
            )
        elif custom_id.startswith(_CONFIRM_PREFIX):
            await self._handle_confirm(
                interaction=interaction, public_id=custom_id.removeprefix(_CONFIRM_PREFIX)
            )


async def setup(bot: DiscordBot) -> None:
    """Set up the cog.

    Args:
        bot (DiscordBot): Discord bot instance.
    """
    get_config_schema_service().register_schema(PURGE_CONFIG_SCHEMA)
    await bot.add_cog(PurgeCog(bot))
    logger.info("PurgeCog loaded")


async def teardown(bot: DiscordBot) -> None:
    """Clean up the cog.

    Args:
        bot (DiscordBot): Discord bot instance.
    """
    cog = bot.get_cog("PurgeCog")
    if cog and isinstance(cog, PurgeCog):
        # Unregister all commands
        for guild_id in list(cog._registered_commands.keys()):
            guild = bot.get_guild(guild_id)
            if guild:
                await cog._unregister_guild_commands(guild)
    get_config_schema_service().unregister_schema(COG_NAME)
    logger.info("PurgeCog unloaded")
