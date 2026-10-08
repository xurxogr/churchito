"""Base for cogs that register per-guild slash commands from their configuration.

Purge, roles and stockpile all follow the same lifecycle: read the enabled
flag and the configuration from a per-guild cache, register commands whose
names come from that configuration, push the guild tree to Discord, and
re-evaluate on dashboard callbacks, guild join/leave and extension reloads.
Only how the commands are built differs, so that part is left to the
subclass via ``_register_guild_commands``.
"""

import logging
from contextlib import suppress
from typing import Any, override

import discord
from discord.ext import commands

from discord_bot.bot import DiscordBot
from discord_bot.common.services.cog_config_cache import CogConfigCache
from discord_bot.common.utils.command_sync import CommandSyncError, sync_guild_commands

logger = logging.getLogger(__name__)


class GuildCommandCog(commands.Cog):
    """Cog whose slash commands are registered per guild from its configuration.

    Subclasses implement ``_register_guild_commands`` and record every
    command they add to the tree in ``self._registered_commands[guild.id]``
    (``{key: command_name}``) so the base can remove and recover them.

    Attributes:
        command_registration_keys (frozenset[str]): Config keys whose change
            re-registers the guild commands from ``on_config_changed``.
    """

    command_registration_keys: frozenset[str] = frozenset()

    def __init__(self, *, bot: DiscordBot, cog_name: str, label: str) -> None:
        """Initialize the shared state.

        Args:
            bot (DiscordBot): Discord bot instance.
            cog_name (str): Cog name used for configuration lookups.
            label (str): Short label for sync log lines (e.g. "stockpile").
        """
        self.bot = bot
        self._label = label
        # Commands this instance added to the tree: {guild_id: {key: command_name}}
        self._registered_commands: dict[int, dict[str, str]] = {}
        # Enabled flag + config per guild; refreshed on dashboard callbacks
        self._config_cache = CogConfigCache(database=bot.database, cog_name=cog_name)

    def get_locked_options(self) -> dict[str, dict[str, Any]]:
        """Get options locked by deployment configuration.

        Returns:
            dict[str, dict[str, Any]]: Map of key -> {locked, reason}
        """
        return {}

    # =========================================================================
    # Config helpers
    # =========================================================================

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Check if the cog is enabled in a guild (cached).

        Args:
            guild_id (int): Guild ID.

        Returns:
            bool: True if enabled.
        """
        return (await self._config_cache.get(guild_id)).enabled

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Get all cog configuration for a guild (cached).

        Args:
            guild_id (int): Guild ID.

        Returns:
            dict[str, Any]: Cog configuration.
        """
        return (await self._config_cache.get(guild_id)).config

    async def _config_if_enabled(self, guild: discord.Guild) -> dict[str, Any] | None:
        """Return the guild configuration, or drop its commands when the cog is disabled.

        Args:
            guild (discord.Guild): Discord guild.

        Returns:
            dict[str, Any] | None: Configuration when enabled, None otherwise.
        """
        if await self._is_cog_enabled(guild.id):
            return await self._get_config(guild.id)
        logger.debug(f"[{guild.name}] {type(self).__name__} disabled, not registering commands")
        if guild.id in self._registered_commands:
            await self._unregister_guild_commands(guild)
        return None

    # =========================================================================
    # Dynamic command registration
    # =========================================================================

    async def _register_guild_commands(self, guild: discord.Guild) -> None:
        """Register this cog's commands for a guild based on its configuration.

        Args:
            guild (discord.Guild): Discord guild.

        Raises:
            NotImplementedError: Always; subclasses provide the registration.
        """
        raise NotImplementedError

    async def _unregister_guild_commands(self, guild: discord.Guild) -> None:
        """Remove the tracked commands of a guild from the command tree.

        Args:
            guild (discord.Guild): Discord guild.
        """
        tracked = self._registered_commands.pop(guild.id, {})
        for command_name in tracked.values():
            self.bot.tree.remove_command(command_name, guild=guild)
            logger.info(f"[{guild.name}] Command '/{command_name}' removed")

    async def _unregister_all_guild_commands(self) -> None:
        """Remove the tracked commands of every guild from the command tree."""
        for guild_id in list(self._registered_commands):
            guild = self.bot.get_guild(guild_id)
            if guild is None:
                del self._registered_commands[guild_id]
                continue
            await self._unregister_guild_commands(guild)

    async def _sync_guild_commands(self, guild: discord.Guild) -> None:
        """Sync commands of a guild with Discord.

        Args:
            guild (discord.Guild): Discord guild.

        Raises:
            CommandSyncError: If Discord rejects the sync (already logged).
        """
        await sync_guild_commands(tree=self.bot.tree, guild=guild, label=self._label)

    async def recover_guild_commands(self, guild: discord.Guild) -> bool:
        """Put back the guild's commands that Discord still offers but the tree lost.

        Called by the bot on ``CommandNotFound``. Tracked names whose command
        is no longer in the tree are forgotten first, otherwise the regular
        registration would skip them as already registered under that name.

        Args:
            guild (discord.Guild): Guild whose commands went stale.

        Returns:
            bool: True when commands were registered and a sync was attempted.
        """
        tracked = self._registered_commands.get(guild.id)
        if tracked is not None:
            self._registered_commands[guild.id] = {
                key: name
                for key, name in tracked.items()
                if self.bot.tree.get_command(name, guild=guild) is not None
            }
        before = dict(self._registered_commands.get(guild.id, {}))

        await self._register_guild_commands(guild)

        name = type(self).__name__
        if self._registered_commands.get(guild.id, {}) == before:
            logger.debug(f"[{guild.name}] {name} commands already in the tree, nothing to do")
            return False
        logger.info(f"[{guild.name}] {name} commands restored, syncing with Discord")
        with suppress(CommandSyncError):
            await self._sync_guild_commands(guild)
        return True

    # =========================================================================
    # Lifecycle
    # =========================================================================

    @override
    async def cog_load(self) -> None:
        """Register commands right away when the cog is (re)loaded on a running bot.

        At startup the guilds are not available yet, so registration waits for
        ``on_ready``; after a dashboard reload the bot is already ready and
        ``on_ready`` will not fire again.
        """
        if self.bot.is_ready():
            await self._start()

    @override
    async def cog_unload(self) -> None:
        """Drop this instance's commands from the tree so a reloaded cog can register them.

        The tree keeps dynamically added commands (bound to this instance's
        callbacks) across an extension reload; without this the new instance
        would see every name as taken and the old code would keep serving.
        """
        await self._unregister_all_guild_commands()

    async def _start(self) -> None:
        """Register the commands in every guild and sync the guilds that changed.

        Subclasses extend this with the state they restore at startup.
        """
        name = type(self).__name__
        logger.info(f"{name}: Registering commands in all guilds...")
        changed_guilds: list[discord.Guild] = []
        for guild in self.bot.guilds:
            before = dict(self._registered_commands.get(guild.id, {}))
            try:
                await self._register_guild_commands(guild)
            except Exception as e:
                logger.error(f"[{guild.name}] Error registering {self._label} commands: {e}")
                continue
            if self._registered_commands.get(guild.id, {}) != before:
                changed_guilds.append(guild)

        # Sync only guilds whose registration changed and completed cleanly:
        # READY fires again on every reconnect with nothing new to push, and
        # syncing after a failure would push a partial tree and wipe the
        # guild's existing commands.
        for guild in changed_guilds:
            with suppress(CommandSyncError):
                await self._sync_guild_commands(guild)

        logger.info(f"{name}: Command registration completed")

    # =========================================================================
    # Event listeners
    # =========================================================================

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Register commands when the bot is ready."""
        await self._start()

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Register commands when the bot joins a guild.

        Args:
            guild (discord.Guild): Guild the bot joined.
        """
        logger.info(f"[{guild.name}] {type(self).__name__}: Bot joined, registering commands...")
        await self._register_guild_commands(guild)
        if guild.id in self._registered_commands:
            with suppress(CommandSyncError):
                await self._sync_guild_commands(guild)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop guild commands and cached config when the bot leaves a guild.

        Subclasses that keep more per-guild state override this (keeping the
        listener decorator) and call ``super()``.

        Args:
            guild (discord.Guild): Guild the bot left.
        """
        await self._unregister_guild_commands(guild)
        self._config_cache.invalidate(guild.id)

    # =========================================================================
    # Config change callbacks (dashboard)
    # =========================================================================

    async def on_cog_toggled(self, guild: discord.Guild, enabled: bool) -> None:
        """Register or remove the commands when the cog is enabled or disabled.

        Args:
            guild (discord.Guild): Guild where the state changed.
            enabled (bool): True if enabled.

        Raises:
            CommandSyncError: If Discord rejects the command sync.
        """
        self._config_cache.invalidate(guild.id)
        name = type(self).__name__
        if enabled:
            logger.info(f"[{guild.name}] {name} enabled, registering commands...")
            await self._register_guild_commands(guild)
            if guild.id in self._registered_commands:
                await self._sync_guild_commands(guild)
        else:
            logger.info(f"[{guild.name}] {name} disabled, removing commands...")
            await self._unregister_guild_commands(guild)
            await self._sync_guild_commands(guild)

    async def on_config_changed(self, guild: discord.Guild, keys: list[str]) -> None:
        """Re-register the commands when a key they depend on changes.

        The dashboard saves every changed option in a single call, so the
        commands are re-registered and synced inline; failures propagate to
        the caller so the dashboard can report them.

        Args:
            guild (discord.Guild): Guild where configuration changed.
            keys (list[str]): Configuration keys that changed.

        Raises:
            CommandSyncError: If Discord rejects the command sync.
        """
        self._config_cache.invalidate(guild.id)
        changed = set(keys) & self.command_registration_keys
        if changed:
            logger.info(f"[{guild.name}] Config {changed} changed, re-registering commands...")
            await self._register_guild_commands(guild)
            await self._sync_guild_commands(guild)
