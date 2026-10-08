"""Stockpile management cog."""

import logging
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, override

import discord
from discord import app_commands
from discord.ext import commands

from discord_bot.bot import DiscordBot
from discord_bot.common.schemas.embed_section import EmbedConfig
from discord_bot.common.services.cog_config_cache import CogConfigCache
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.embed_builder import PlaceholderContext, build_embed
from discord_bot.common.utils import (
    KeyedLocks,
    choose_command_name,
    delete_message,
    get_hex_display_name,
    has_any_of_roles,
    is_valid_city,
    is_valid_hex,
    load_hex_cities,
    utc_timestamp,
)
from discord_bot.common.utils.command_sync import CommandSyncError, sync_guild_commands
from discord_bot.common.utils.ttl_cache import TTLCache
from discord_bot.stockpile.config import COG_NAME, STOCKPILE_CONFIG_SCHEMA
from discord_bot.stockpile.enums import ConfigKey, ShowMode
from discord_bot.stockpile.formatters import (
    build_stockpile_embed_context,
    build_stockpile_placeholder_data,
    format_message,
    format_stockpile_list,
    group_stockpiles_by_location,
    validate_code,
)
from discord_bot.stockpile.models import Stockpile
from discord_bot.stockpile.service import (
    StockpileNameRow,
    StockpileService,
    distinct_names,
    names_at_location,
)

logger = logging.getLogger(__name__)

# Discord fires an autocomplete request per keystroke; the guild's name rows
# are kept this long so one typed name costs one query instead of one per key
_NAME_ROWS_TTL_SECONDS = 10.0


def _duplicate_message(*, name: str, existing: Stockpile, user_role_ids: list[int]) -> str:
    """Build the error shown when a stockpile name is already taken.

    Uniqueness is guild-wide, so the existing stockpile may sit at a location
    the user never typed. Its location is only revealed when the user is
    allowed to view it.

    Args:
        name (str): Requested stockpile name
        existing (Stockpile): Stockpile already holding that name
        user_role_ids (list[int]): Role IDs of the user running the command

    Returns:
        str: Error message
    """
    if not existing.can_view(user_role_ids):
        return f"A stockpile named **{name}** already exists."
    existing_hex_display = get_hex_display_name(existing.hex_key)
    return (
        f"A stockpile named **{name}** already exists at "
        f"**{existing_hex_display}** - **{existing.city}**."
    )


# Command key -> (config key holding the name, default name, description)
STOCKPILE_COMMANDS: dict[str, tuple[str, str, str]] = {
    "add": (ConfigKey.ADD_COMMAND_NAME, "stockpile_add", "Add a new stockpile"),
    "show": (ConfigKey.SHOW_COMMAND_NAME, "stockpile_show", "Show stockpiles"),
    "delete": (ConfigKey.DELETE_COMMAND_NAME, "stockpile_delete", "Delete a stockpile"),
    "edit": (ConfigKey.EDIT_COMMAND_NAME, "stockpile_edit", "Edit a stockpile's code"),
}


class StockpileCog(commands.Cog):
    """Cog for stockpile management."""

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the stockpile cog.

        Args:
            bot (DiscordBot): Bot instance
        """
        self.bot = bot
        # Track registered commands per guild:
        # {guild_id: {"add": name, "show": name, "delete": name, "edit": name}}
        self._registered_commands: dict[int, dict[str, str]] = {}
        # Per-guild locks so overlapping add commands cannot both create a
        # stockpile with the same name (names are only unique app-side)
        self._creation_locks = KeyedLocks()
        # Per-guild locks so overlapping commands replace the pinned message
        # one at a time: both would otherwise delete the same stored ID and
        # leave the extra message they post orphaned in the channel
        self._pinned_locks = KeyedLocks()
        # Per-guild enabled flag + config: every command, autocomplete and
        # role filter reads them, so they are served from memory and
        # invalidated on config changes, toggles, guild removal and after
        # the cog stores the pinned message IDs itself
        self._config_cache = CogConfigCache(database=bot.database, cog_name=COG_NAME)
        # Name/location/view-role rows per guild for the name autocompletes,
        # dropped after every stockpile write the cog performs
        self._name_rows: TTLCache[int, list[StockpileNameRow]] = TTLCache(
            ttl_seconds=_NAME_ROWS_TTL_SECONDS
        )

    def get_locked_options(self) -> dict[str, dict[str, Any]]:
        """Get options locked by deployment configuration.

        Returns:
            dict[str, dict[str, Any]]: Map of key -> {locked, reason}
        """
        return {}

    # ===== DYNAMIC COMMAND REGISTRATION =====

    async def _register_guild_commands(self, guild: discord.Guild) -> None:
        """Register stockpile commands for a guild.

        Args:
            guild (discord.Guild): Discord guild
        """
        if not await self._is_cog_enabled(guild.id):
            logger.debug(f"[{guild.name}] Stockpile cog disabled, not registering commands")
            if guild.id in self._registered_commands:
                await self._unregister_guild_commands(guild)
            return

        config = await self._get_config(guild.id)

        # Only register commands if a command channel is configured
        command_channel = config.get(ConfigKey.COMMAND_CHANNEL)
        if not command_channel:
            logger.debug(f"[{guild.name}] No command channel configured, not registering commands")
            if guild.id in self._registered_commands:
                await self._unregister_guild_commands(guild)
            return

        if guild.id not in self._registered_commands:
            self._registered_commands[guild.id] = {}

        # Register commands with configured names (invalid names fall back to defaults)
        for key, (name_key, default_name, description) in STOCKPILE_COMMANDS.items():
            await self._register_command(
                guild, key, config.get(name_key, default_name), description
            )

    async def _register_command(
        self,
        guild: discord.Guild,
        key: str,
        name: str,
        description: str,
    ) -> None:
        """Register a single stockpile command.

        Names Discord would reject (uppercase, spaces, ...) or that another
        command already uses fall back to the default name for ``key`` so the
        command stays available.

        Args:
            guild (discord.Guild): Discord guild
            key (str): Command key for tracking
            name (str): Configured command name
            description (str): Command description
        """
        if key not in STOCKPILE_COMMANDS:
            return

        old_name = self._registered_commands.get(guild.id, {}).get(key)
        chosen = choose_command_name(
            tree=self.bot.tree,
            guild=guild,
            configured=name,
            default=STOCKPILE_COMMANDS[key][1],
            current=old_name,
        )
        if chosen is None or chosen == old_name:
            return  # Nothing registrable, or already registered under this name
        name = chosen

        factories = {
            "add": self._create_add_command,
            "show": self._create_show_command,
            "delete": self._create_delete_command,
            "edit": self._create_edit_command,
        }
        cmd = factories[key](name, description)

        # Only drop the old command once the new one exists, so a failure here
        # never leaves the guild without the command.
        if old_name:
            self.bot.tree.remove_command(old_name, guild=guild)
            logger.info(f"[{guild.name}] Command '/{old_name}' removed")

        self.bot.tree.add_command(cmd, guild=guild)
        self._registered_commands[guild.id][key] = name
        logger.info(f"[{guild.name}] Command '/{name}' registered")

    def _create_add_command(
        self, name: str, description: str
    ) -> app_commands.Command[Any, Any, Any]:
        """Create the stockpile_add command.

        Args:
            name (str): Command name
            description (str): Command description

        Returns:
            app_commands.Command: The command
        """

        @app_commands.command(name=name, description=description)
        @app_commands.describe(
            hex="The hex location",
            city="The city within the hex",
            stockpile_name="Stockpile name (max 10 characters)",
            code="6-digit access code",
            role1="First role that can view this stockpile",
            role2="Second role that can view (optional)",
            role3="Third role that can view (optional)",
        )
        @app_commands.autocomplete(
            hex=self.hex_autocomplete,
            city=self.city_autocomplete,
            role1=self.role1_autocomplete,
            role2=self.role2_autocomplete,
            role3=self.role3_autocomplete,
        )
        async def stockpile_add_cmd(
            interaction: discord.Interaction,
            hex: str,
            city: str,
            stockpile_name: str,
            code: str,
            role1: str,
            role2: str | None = None,
            role3: str | None = None,
        ) -> None:
            await self._handle_stockpile_add(
                interaction, hex, city, stockpile_name, code, role1, role2, role3
            )

        return stockpile_add_cmd

    def _create_show_command(
        self, name: str, description: str
    ) -> app_commands.Command[Any, Any, Any]:
        """Create the stockpile_show command.

        Args:
            name (str): Command name
            description (str): Command description

        Returns:
            app_commands.Command: The command
        """

        @app_commands.command(name=name, description=description)
        @app_commands.describe(
            hex="Filter by hex (optional)",
            city="Filter by city (optional, requires hex)",
        )
        @app_commands.autocomplete(hex=self.hex_autocomplete, city=self.city_autocomplete)
        async def stockpile_show_cmd(
            interaction: discord.Interaction,
            hex: str | None = None,
            city: str | None = None,
        ) -> None:
            await self._handle_stockpile_show(interaction, hex, city)

        return stockpile_show_cmd

    def _create_delete_command(
        self, name: str, description: str
    ) -> app_commands.Command[Any, Any, Any]:
        """Create the stockpile_delete command.

        Args:
            name (str): Command name
            description (str): Command description

        Returns:
            app_commands.Command: The command
        """

        @app_commands.command(name=name, description=description)
        @app_commands.describe(
            hex="The hex location",
            city="The city within the hex",
            stockpile_name="The stockpile name to delete",
        )
        @app_commands.autocomplete(
            hex=self.hex_autocomplete,
            city=self.city_autocomplete,
            stockpile_name=self.stockpile_name_autocomplete,
        )
        async def stockpile_delete_cmd(
            interaction: discord.Interaction,
            hex: str,
            city: str,
            stockpile_name: str,
        ) -> None:
            await self._handle_stockpile_delete(interaction, hex, city, stockpile_name)

        return stockpile_delete_cmd

    def _create_edit_command(
        self, name: str, description: str
    ) -> app_commands.Command[Any, Any, Any]:
        """Create the stockpile_edit command.

        Args:
            name (str): Command name
            description (str): Command description

        Returns:
            app_commands.Command: The command
        """

        @app_commands.command(name=name, description=description)
        @app_commands.describe(
            stockpile_name="The stockpile name to edit",
            code="New 6-digit access code",
            hex="The hex location (only needed if the name is ambiguous)",
            city="The city within the hex (only needed if the name is ambiguous)",
        )
        @app_commands.autocomplete(
            stockpile_name=self.edit_stockpile_name_autocomplete,
            hex=self.hex_autocomplete,
            city=self.city_autocomplete,
        )
        async def stockpile_edit_cmd(
            interaction: discord.Interaction,
            stockpile_name: str,
            code: str,
            hex: str | None = None,
            city: str | None = None,
        ) -> None:
            await self._handle_stockpile_edit(interaction, stockpile_name, code, hex, city)

        return stockpile_edit_cmd

    async def _unregister_guild_commands(self, guild: discord.Guild) -> None:
        """Remove registered commands from a guild.

        Args:
            guild (discord.Guild): Discord guild
        """
        commands = self._registered_commands.get(guild.id, {})
        for _key, command_name in list(commands.items()):
            self.bot.tree.remove_command(command_name, guild=guild)
            logger.info(f"[{guild.name}] Command '/{command_name}' removed")
        if guild.id in self._registered_commands:
            del self._registered_commands[guild.id]

    async def _sync_guild_commands(self, guild: discord.Guild) -> None:
        """Sync commands of a guild with Discord.

        Args:
            guild (discord.Guild): Discord guild.

        Raises:
            CommandSyncError: If Discord rejects the sync (already logged).
        """
        await sync_guild_commands(tree=self.bot.tree, guild=guild, label="stockpile")

    # ===== LIFECYCLE =====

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

    async def recover_guild_commands(self, guild: discord.Guild) -> bool:
        """Put back the guild's commands that Discord still offers but the tree lost.

        Called by the bot on ``CommandNotFound``. Tracked names whose command
        is no longer in the tree are forgotten first, otherwise the regular
        registration would skip them as already registered under that name.

        Args:
            guild (discord.Guild): Guild whose commands went stale

        Returns:
            bool: True when commands were registered and a sync was attempted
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

        if self._registered_commands.get(guild.id, {}) == before:
            logger.debug(f"[{guild.name}] Stockpile commands already in the tree, nothing to do")
            return False
        logger.info(f"[{guild.name}] Stockpile commands restored, syncing with Discord")
        with suppress(CommandSyncError):
            await self._sync_guild_commands(guild)
        return True

    async def _unregister_all_guild_commands(self) -> None:
        """Remove the tracked commands of every guild from the command tree."""
        for guild_id in list(self._registered_commands):
            guild = self.bot.get_guild(guild_id)
            if guild is None:
                del self._registered_commands[guild_id]
                continue
            await self._unregister_guild_commands(guild)

    async def _start(self) -> None:
        """Register stockpile commands in every guild, sync them and restore pinned messages."""
        logger.info("StockpileCog: Registering commands in all guilds...")
        changed_guilds: list[discord.Guild] = []
        for guild in self.bot.guilds:
            before = dict(self._registered_commands.get(guild.id, {}))
            try:
                await self._register_guild_commands(guild)
            except Exception as e:
                logger.error(f"[{guild.name}] Error registering stockpile commands: {e}")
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

        # Restore pinned messages for all guilds
        for guild in self.bot.guilds:
            try:
                await self._update_pinned_message(guild)
            except Exception as e:
                logger.error(f"[{guild.name}] Error restoring pinned message: {e}")

        logger.info("StockpileCog: Command registration completed")

    # ===== EVENT LISTENERS =====

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Register commands when the bot is ready."""
        await self._start()

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Register commands when the bot joins a guild.

        Args:
            guild (discord.Guild): Guild the bot joined
        """
        logger.info(f"[{guild.name}] StockpileCog: Bot joined, registering commands...")
        await self._register_guild_commands(guild)
        if guild.id in self._registered_commands:
            with suppress(CommandSyncError):
                await self._sync_guild_commands(guild)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop guild commands and cached state when the bot leaves a guild.

        Args:
            guild (discord.Guild): Guild the bot left.
        """
        await self._unregister_guild_commands(guild)
        self._config_cache.invalidate(guild.id)
        self._name_rows.invalidate(guild.id)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        """Drop a deleted role from every stockpile's view roles.

        A stockpile that kept the stale ID would be invisible to everyone,
        since nobody can hold a role that no longer exists.

        Args:
            role (discord.Role): Role that was deleted
        """
        guild = role.guild
        async with self.bot.database.session() as session:
            service = StockpileService(session=session)
            updated = await service.remove_view_role(
                guild_id=guild.id,
                role_id=role.id,
                guild_name=guild.name,
            )
            await session.commit()
        self._name_rows.invalidate(guild.id)

        if updated:
            await self._update_pinned_message(guild)

    # ===== CONFIG CHANGE CALLBACKS =====

    async def on_config_changed(self, guild: discord.Guild, keys: list[str]) -> None:
        """Handle configuration changes from the web dashboard.

        Args:
            guild (discord.Guild): Guild where configuration changed
            keys (list[str]): List of configuration keys that changed
        """
        self._config_cache.invalidate(guild.id)
        keys_set = set(keys)

        # Keys that affect command registration
        command_registration_keys = {
            ConfigKey.ADD_COMMAND_NAME,
            ConfigKey.SHOW_COMMAND_NAME,
            ConfigKey.DELETE_COMMAND_NAME,
            ConfigKey.EDIT_COMMAND_NAME,
            ConfigKey.COMMAND_CHANNEL,
        }

        if keys_set & command_registration_keys:
            changed = keys_set & command_registration_keys
            logger.info(f"[{guild.name}] Config {changed} changed, re-registering commands...")
            await self._register_guild_commands(guild)
            await self._sync_guild_commands(guild)

        # Keys that affect pinned message
        pinned_message_keys = {
            ConfigKey.PINNED_HEADER_TEXT,
            ConfigKey.PINNED_ITEM_TEXT,
            ConfigKey.COMMAND_CHANNEL,
        }

        if keys_set & pinned_message_keys:
            changed = keys_set & pinned_message_keys
            logger.info(f"[{guild.name}] Config {changed} changed, updating pinned message...")
            await self._update_pinned_message(guild)

    async def on_cog_toggled(self, guild: discord.Guild, enabled: bool) -> None:
        """Handle when the cog is enabled or disabled.

        Args:
            guild (discord.Guild): Guild where state changed
            enabled (bool): True if enabled, False if disabled
        """
        self._config_cache.invalidate(guild.id)
        if enabled:
            logger.info(f"[{guild.name}] Stockpile cog enabled, registering commands...")
            await self._register_guild_commands(guild)
            if guild.id in self._registered_commands:
                await self._sync_guild_commands(guild)
            # Create pinned message if configured
            await self._update_pinned_message(guild)
        else:
            logger.info(f"[{guild.name}] Stockpile cog disabled, removing commands...")
            await self._unregister_guild_commands(guild)
            await self._sync_guild_commands(guild)
            # Delete pinned message
            await self._delete_pinned_message(guild)

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Check if the cog is enabled for a guild (cached).

        Args:
            guild_id (int): Guild ID

        Returns:
            bool: True if enabled
        """
        return (await self._config_cache.get(guild_id)).enabled

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Get all config for this cog (cached).

        Args:
            guild_id (int): Guild ID

        Returns:
            dict[str, Any]: Configuration values
        """
        return (await self._config_cache.get(guild_id)).config

    async def _update_pinned_message(self, guild: discord.Guild) -> None:
        """Update the pinned message showing all stockpiles.

        Posts a fresh message at the bottom of the channel and then deletes
        the previous one (if any), so a failed send never erases the board.
        Serialized per guild: see _pinned_locks.

        Args:
            guild (discord.Guild): Guild to update pinned message for
        """
        async with self._pinned_locks.acquire(guild.id):
            await self._replace_pinned_message(guild=guild)

    async def _replace_pinned_message(self, guild: discord.Guild) -> None:
        """Post a fresh pinned message and delete the stored one.

        The database is only touched in two short sessions, before and after
        the Discord calls, so a slow send never holds a connection.

        Args:
            guild (discord.Guild): Guild to update pinned message for
        """
        async with self.bot.database.session() as session:
            config_service = ConfigService(session=session)
            config = await config_service.get_all_config(guild_id=guild.id, cog_name=COG_NAME)
            service = StockpileService(session=session)
            stockpiles = list(await service.get_all_for_guild(guild.id))

        # Check if enabled (both templates configured)
        header_template = config.get(ConfigKey.PINNED_HEADER_TEXT)
        item_template = config.get(ConfigKey.PINNED_ITEM_TEXT)
        if not header_template or not item_template:
            return

        channel_id = config.get(ConfigKey.COMMAND_CHANNEL)
        if not channel_id:
            return

        channel = guild.get_channel(channel_id)
        if not channel or not isinstance(channel, discord.TextChannel):
            return

        old_message_id = config.get(ConfigKey.PINNED_MESSAGE_ID)
        old_channel_id = config.get(ConfigKey.PINNED_CHANNEL_ID)

        # Format message as embed (no role filtering)
        embed = format_stockpile_list(
            stockpiles,
            header_template,
            item_template,
            guild,
            get_hex_display_name,
        )

        # Handle empty case
        if embed is None:
            empty_text = config.get(ConfigKey.SHOW_EMPTY_TEXT) or "No stockpiles"
            embed = discord.Embed(description=empty_text)

        # Send the new message BEFORE deleting the old one, so a failed
        # send keeps the previous board visible instead of erasing it
        try:
            new_message = await channel.send(embed=embed)
        except discord.Forbidden:
            logger.warning(f"[{guild.name}] Cannot send pinned message: no permission")
            return
        except Exception as e:
            logger.error(f"[{guild.name}] Error sending pinned message: {e}")
            return

        # Delete the replaced message (if any)
        if old_message_id and old_channel_id:
            await delete_message(guild, old_channel_id, old_message_id)

        await self._store_pinned_location(
            guild=guild, message_id=new_message.id, channel_id=channel.id
        )
        logger.info(f"[{guild.name}] Pinned message updated in #{channel.name}")

    async def _delete_pinned_message(self, guild: discord.Guild) -> None:
        """Delete the pinned message for a guild.

        Args:
            guild (discord.Guild): Guild to delete pinned message for
        """
        async with self._pinned_locks.acquire(guild.id):
            async with self.bot.database.session() as session:
                config_service = ConfigService(session=session)
                config = await config_service.get_all_config(guild_id=guild.id, cog_name=COG_NAME)

            old_message_id = config.get(ConfigKey.PINNED_MESSAGE_ID)
            old_channel_id = config.get(ConfigKey.PINNED_CHANNEL_ID)

            if not old_message_id or not old_channel_id:
                return

            await delete_message(guild, old_channel_id, old_message_id)

            await self._store_pinned_location(guild=guild, message_id=None, channel_id=None)
            logger.info(f"[{guild.name}] Pinned message deleted")

    async def _store_pinned_location(
        self, guild: discord.Guild, message_id: int | None, channel_id: int | None
    ) -> None:
        """Persist (or clear) where the pinned message lives.

        Args:
            guild (discord.Guild): Guild the pinned message belongs to
            message_id (int | None): New message ID, or None to clear it
            channel_id (int | None): New channel ID, or None to clear it
        """
        async with self.bot.database.session() as session:
            config_service = ConfigService(session=session)
            await config_service.set_value(
                guild.id, COG_NAME, ConfigKey.PINNED_MESSAGE_ID, message_id
            )
            await config_service.set_value(
                guild.id, COG_NAME, ConfigKey.PINNED_CHANNEL_ID, channel_id
            )
            await session.commit()
        self._config_cache.invalidate(guild.id)

    async def _check_channel(
        self,
        interaction: discord.Interaction,
        config: dict[str, Any],
    ) -> bool:
        """Check if command is used in the correct channel.

        Args:
            interaction (discord.Interaction): Discord interaction
            config (dict[str, Any]): Cog configuration

        Returns:
            bool: True if channel is correct or not configured, False otherwise
        """
        command_channel_id = config.get(ConfigKey.COMMAND_CHANNEL)
        if not command_channel_id:
            # No channel configured, allow anywhere
            return True

        if interaction.channel_id == command_channel_id:
            return True

        # Wrong channel - send error message
        channel = interaction.guild.get_channel(command_channel_id) if interaction.guild else None
        channel_mention = channel.mention if channel else f"<#{command_channel_id}>"
        error_msg = (
            config.get(ConfigKey.WRONG_CHANNEL_TEXT)
            or "This command can only be used in {channel}."
        )
        error_msg = error_msg.replace("{channel}", channel_mention)

        await interaction.response.send_message(error_msg, ephemeral=True)
        return False

    async def _send_add_notification(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
        name: str,
        hex_display: str,
        city: str,
        code: str,
        roles: list[discord.Role],
        creator: discord.Member,
        created_at: datetime,
    ) -> None:
        """Send notification embed when a stockpile is added.

        Args:
            guild (discord.Guild): Discord guild
            config (dict[str, Any]): Cog configuration
            name (str): Stockpile name
            hex_display (str): Hex display name
            city (str): City name
            code (str): Access code
            roles (list[discord.Role]): View roles
            creator (discord.Member): User who created the stockpile
            created_at (datetime): Creation timestamp
        """
        channel_id = config.get(ConfigKey.COMMAND_CHANNEL)
        embed_config_data = config.get(ConfigKey.ADD_NOTIFICATION_TEXT)

        if not channel_id or not embed_config_data:
            return

        channel = guild.get_channel(channel_id)
        if not channel or not isinstance(channel, discord.TextChannel):
            return

        # Build context using shared function
        extra_data = build_stockpile_embed_context(
            name=name,
            code=code,
            hex_display=hex_display,
            city=city,
            created_at=created_at,
            roles=roles,
            creator=creator,
            guild=guild,
        )

        context = PlaceholderContext(
            guild=guild,
            member=creator,
            extra_data=extra_data,
        )

        # Build embed from config
        embed_config = EmbedConfig(**embed_config_data)
        embed = build_embed(embed_config, context)

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            logger.warning(f"[{guild.name}] Cannot send add notification: no permission")
        except Exception as e:
            logger.error(f"[{guild.name}] Error sending add notification: {e}")

    async def _send_delete_notification(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
        name: str,
        hex_display: str,
        city: str,
        code: str,
        view_role_ids: list[int],
        created_by: int,
        created_at: datetime,
        deleted_by: discord.Member,
    ) -> None:
        """Send notification embed when a stockpile is deleted.

        Args:
            guild (discord.Guild): Discord guild
            config (dict[str, Any]): Cog configuration
            name (str): Stockpile name
            hex_display (str): Hex display name
            city (str): City name
            code (str): Access code (captured before deletion)
            view_role_ids (list[int]): Role IDs that could view (captured before deletion)
            created_by (int): User ID who created (captured before deletion)
            created_at (datetime): Creation timestamp (captured before deletion)
            deleted_by (discord.Member): User who deleted the stockpile
        """
        channel_id = config.get(ConfigKey.COMMAND_CHANNEL)
        embed_config_data = config.get(ConfigKey.DELETE_NOTIFICATION_TEXT)

        if not channel_id or not embed_config_data:
            return

        channel = guild.get_channel(channel_id)
        if not channel or not isinstance(channel, discord.TextChannel):
            return

        # Build context using shared function
        extra_data = build_stockpile_embed_context(
            name=name,
            code=code,
            hex_display=hex_display,
            city=city,
            created_at=created_at,
            role_ids=view_role_ids,
            creator_id=created_by,
            guild=guild,
            deleted_by=deleted_by,
        )

        context = PlaceholderContext(
            guild=guild,
            member=deleted_by,
            extra_data=extra_data,
        )

        # Build embed from config
        embed_config = EmbedConfig(**embed_config_data)
        embed = build_embed(embed_config, context)

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            logger.warning(f"[{guild.name}] Cannot send delete notification: no permission")
        except Exception as e:
            logger.error(f"[{guild.name}] Error sending delete notification: {e}")

    async def _send_edit_notification(
        self,
        guild: discord.Guild,
        config: dict[str, Any],
        name: str,
        hex_display: str,
        city: str,
        code: str,
        view_role_ids: list[int],
        created_by: int,
        created_at: datetime,
        edited_by: discord.Member,
    ) -> None:
        """Send notification embed when a stockpile's code is edited.

        Args:
            guild (discord.Guild): Discord guild
            config (dict[str, Any]): Cog configuration
            name (str): Stockpile name
            hex_display (str): Hex display name
            city (str): City name
            code (str): New access code
            view_role_ids (list[int]): Role IDs that can view
            created_by (int): User ID who originally created the stockpile
            created_at (datetime): Original creation timestamp
            edited_by (discord.Member): User who edited the stockpile
        """
        channel_id = config.get(ConfigKey.COMMAND_CHANNEL)
        embed_config_data = config.get(ConfigKey.EDIT_NOTIFICATION_TEXT)

        if not channel_id or not embed_config_data:
            return

        channel = guild.get_channel(channel_id)
        if not channel or not isinstance(channel, discord.TextChannel):
            return

        # Build context using shared function
        extra_data = build_stockpile_embed_context(
            name=name,
            code=code,
            hex_display=hex_display,
            city=city,
            created_at=created_at,
            role_ids=view_role_ids,
            creator_id=created_by,
            guild=guild,
        )
        extra_data["edited_by"] = edited_by.display_name
        extra_data["edited_by_mention"] = edited_by.mention

        context = PlaceholderContext(
            guild=guild,
            member=edited_by,
            extra_data=extra_data,
        )

        # Build embed from config
        embed_config = EmbedConfig(**embed_config_data)
        embed = build_embed(embed_config, context)

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            logger.warning(f"[{guild.name}] Cannot send edit notification: no permission")
        except Exception as e:
            logger.error(f"[{guild.name}] Error sending edit notification: {e}")

    # ===== AUTOCOMPLETE HANDLERS =====

    async def _get_allowed_roles(
        self,
        guild: discord.Guild,
        exclude_role_ids: set[int] | None = None,
    ) -> list[discord.Role]:
        """Get allowed view roles for a guild, optionally excluding some.

        Args:
            guild (discord.Guild): Discord guild
            exclude_role_ids (set[int] | None): Role IDs to exclude from the list

        Returns:
            list[discord.Role]: Filtered list of allowed roles
        """
        config = await self._get_config(guild.id)
        allowed_role_ids = config.get(ConfigKey.ALLOWED_VIEW_ROLES) or []

        if not allowed_role_ids:
            return []

        exclude = exclude_role_ids or set()
        roles = []
        for role_id in allowed_role_ids:
            if role_id in exclude:
                continue
            role = guild.get_role(role_id)
            if role:
                roles.append(role)

        return roles

    async def role1_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for first role selection.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching role choices
        """
        if not interaction.guild:
            return []

        roles = await self._get_allowed_roles(interaction.guild)
        current_lower = current.lower()

        choices = [
            app_commands.Choice(name=role.name, value=str(role.id))
            for role in roles
            if current_lower in role.name.lower()
        ]
        return choices[:25]

    async def role2_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for second role selection, excluding role1.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching role choices
        """
        if not interaction.guild:
            return []

        # Exclude role1 if selected
        exclude: set[int] = set()
        role1_id = getattr(interaction.namespace, "role1", None)
        if role1_id:
            try:
                exclude.add(int(role1_id))
            except ValueError, TypeError:
                pass

        roles = await self._get_allowed_roles(interaction.guild, exclude)
        current_lower = current.lower()

        choices = [
            app_commands.Choice(name=role.name, value=str(role.id))
            for role in roles
            if current_lower in role.name.lower()
        ]
        return choices[:25]

    async def role3_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for third role selection, excluding role1 and role2.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching role choices
        """
        if not interaction.guild:
            return []

        # Exclude role1 and role2 if selected
        exclude: set[int] = set()
        for attr in ("role1", "role2"):
            role_id = getattr(interaction.namespace, attr, None)
            if role_id:
                try:
                    exclude.add(int(role_id))
                except ValueError, TypeError:
                    pass

        roles = await self._get_allowed_roles(interaction.guild, exclude)
        current_lower = current.lower()

        choices = [
            app_commands.Choice(name=role.name, value=str(role.id))
            for role in roles
            if current_lower in role.name.lower()
        ]
        return choices[:25]

    async def hex_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for hex selection.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching hex choices
        """
        hex_data = load_hex_cities()
        current_lower = current.lower()

        choices = [
            app_commands.Choice(name=data["display_name"], value=hex_key)
            for hex_key, data in hex_data.items()
            if current_lower in data["display_name"].lower()
        ]
        return choices[:25]  # Discord limit

    async def city_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for city selection, filtered by selected hex.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching city choices
        """
        hex_key = interaction.namespace.hex
        if not hex_key:
            return []

        hex_data = load_hex_cities()
        cities = hex_data.get(hex_key, {}).get("major_locations", [])
        current_lower = current.lower()

        choices = [
            app_commands.Choice(name=city, value=city)
            for city in cities
            if current_lower in city.lower()
        ]
        return choices[:25]

    async def stockpile_name_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for stockpile name (for delete command).

        Shows only stockpiles accessible to the user.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching stockpile name choices
        """
        if not interaction.guild:
            return []

        hex_key = interaction.namespace.hex
        city = interaction.namespace.city
        if not hex_key or not city:
            return []

        member = interaction.user
        if not isinstance(member, discord.Member):
            return []

        user_role_ids = await self._autocomplete_role_filter(
            member=member, manage_key=ConfigKey.DELETE_ROLES
        )
        current_lower = current.lower()

        rows = await self._get_name_rows(interaction.guild.id)
        names = names_at_location(
            rows=rows, hex_key=hex_key, city=city, user_role_ids=user_role_ids
        )

        choices = [
            app_commands.Choice(name=name, value=name)
            for name in names
            if current_lower in name.lower()
        ]
        return choices[:25]

    async def edit_stockpile_name_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for stockpile name (for edit command).

        Unlike the delete autocomplete, this is not scoped to a hex/city
        since those are optional and only used to disambiguate.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching stockpile name choices
        """
        if not interaction.guild:
            return []

        member = interaction.user
        if not isinstance(member, discord.Member):
            return []

        user_role_ids = await self._autocomplete_role_filter(
            member=member, manage_key=ConfigKey.EDIT_ROLES
        )
        current_lower = current.lower()

        rows = await self._get_name_rows(interaction.guild.id)
        names = distinct_names(rows=rows, user_role_ids=user_role_ids)

        choices = [
            app_commands.Choice(name=name, value=name)
            for name in names
            if current_lower in name.lower()
        ]
        return choices[:25]

    async def _get_name_rows(self, guild_id: int) -> list[StockpileNameRow]:
        """Return the guild's stockpile name rows, loading them at most once per TTL.

        Args:
            guild_id (int): Guild ID

        Returns:
            list[StockpileNameRow]: One row per stockpile in the guild
        """

        async def load() -> list[StockpileNameRow]:
            async with self.bot.database.session() as session:
                return await StockpileService(session=session).get_name_rows(guild_id)

        return await self._name_rows.get_or_load(guild_id, load)

    async def _autocomplete_role_filter(
        self,
        member: discord.Member,
        manage_key: str,
    ) -> list[int] | None:
        """Decide which view-role filter a name autocomplete should apply.

        Members holding one of the configured manage roles (delete or edit)
        may act on any stockpile, so they get every name. Everyone else only
        sees the names they are allowed to view.

        Args:
            member (discord.Member): Member typing the command
            manage_key (str): Config key holding the manage roles for the command

        Returns:
            list[int] | None: The member's role IDs, or None to bypass the filter
        """
        config = await self._get_config(member.guild.id)
        manage_roles = config.get(manage_key) or []
        if has_any_of_roles(member=member, role_ids=manage_roles):
            return None
        return [role.id for role in member.roles]

    # ===== COMMAND HANDLERS =====

    async def _handle_stockpile_add(
        self,
        interaction: discord.Interaction,
        hex: str,
        city: str,
        name: str,
        code: str,
        role1: str,
        role2: str | None = None,
        role3: str | None = None,
    ) -> None:
        """Handle stockpile add command.

        Args:
            interaction (discord.Interaction): Discord interaction
            hex (str): Hex key
            city (str): City name
            name (str): Stockpile name
            code (str): Access code
            role1 (str): First view role ID
            role2 (str | None): Second view role ID
            role3 (str | None): Third view role ID
        """
        if not interaction.guild:
            return

        # Check if cog is enabled
        if not await self._is_cog_enabled(interaction.guild.id):
            await interaction.response.send_message("This feature is not enabled.", ephemeral=True)
            return

        config = await self._get_config(interaction.guild.id)

        # Check if command is used in the correct channel
        if not await self._check_channel(interaction, config):
            return

        member = interaction.user
        if not isinstance(member, discord.Member):
            return

        # Check add permission
        add_roles = config.get(ConfigKey.ADD_ROLES) or []
        if not has_any_of_roles(member=member, role_ids=add_roles):
            await interaction.response.send_message(
                config.get(ConfigKey.NO_PERMISSION_TEXT) or "No permission.",
                ephemeral=True,
            )
            return

        # Validate hex location
        if not is_valid_hex(hex):
            await interaction.response.send_message(
                "Invalid hex location selected.",
                ephemeral=True,
            )
            return

        # Validate city for hex
        if not is_valid_city(hex_key=hex, city=city):
            await interaction.response.send_message(
                "Invalid city selected for this hex.",
                ephemeral=True,
            )
            return

        # Validate name length
        if len(name) > 10:
            await interaction.response.send_message(
                "Stockpile name must be 10 characters or less.",
                ephemeral=True,
            )
            return

        # Validate code format
        if not validate_code(code):
            await interaction.response.send_message(
                config.get(ConfigKey.INVALID_CODE_TEXT) or "Invalid code.",
                ephemeral=True,
            )
            return

        # Convert role ID strings to Role objects
        role_ids_str = [role1]
        if role2:
            role_ids_str.append(role2)
        if role3:
            role_ids_str.append(role3)

        selected_roles: list[discord.Role] = []
        for role_id_str in role_ids_str:
            try:
                role_id = int(role_id_str)
                role = interaction.guild.get_role(role_id)
                if role:
                    selected_roles.append(role)
                else:
                    await interaction.response.send_message(
                        "One or more selected roles no longer exist.",
                        ephemeral=True,
                    )
                    return
            except ValueError, TypeError:
                await interaction.response.send_message(
                    "Invalid role selection.",
                    ephemeral=True,
                )
                return

        # Validate roles are in allowed list
        allowed_view_roles = config.get(ConfigKey.ALLOWED_VIEW_ROLES) or []
        if allowed_view_roles:
            for role in selected_roles:
                if role.id not in allowed_view_roles:
                    await interaction.response.send_message(
                        config.get(ConfigKey.INVALID_ROLES_TEXT) or "Invalid roles.",
                        ephemeral=True,
                    )
                    return

        view_role_ids = [role.id for role in selected_roles]

        # The creator must be able to see what they create: otherwise the
        # stockpile is invisible to them right after the success message
        if not has_any_of_roles(member=member, role_ids=view_role_ids):
            await interaction.response.send_message(
                "You must have at least one of the selected view roles.",
                ephemeral=True,
            )
            return

        hex_display = get_hex_display_name(hex)
        user_role_ids = [role.id for role in member.roles]

        # Check for duplicate stockpile (guild-wide uniqueness). The table has
        # no unique constraint on the name, so check-and-create is serialized
        # per guild to keep two overlapping commands from both creating it
        async with (
            self._creation_locks.acquire(interaction.guild.id),
            self.bot.database.session() as session,
        ):
            service = StockpileService(session=session)
            existing = await service.get_by_guild_and_name(
                guild_id=interaction.guild.id,
                name=name,
            )
            if existing:
                await interaction.response.send_message(
                    _duplicate_message(
                        name=name,
                        existing=existing,
                        user_role_ids=user_role_ids,
                    ),
                    ephemeral=True,
                )
                return

            # Create stockpile
            await service.create(
                guild_id=interaction.guild.id,
                hex_key=hex,
                city=city,
                name=name,
                code=code,
                view_roles=view_role_ids,
                created_by=member.id,
                guild_name=interaction.guild.name,
            )
            await session.commit()
        self._name_rows.invalidate(interaction.guild.id)

        # Send success message (if configured)
        now = datetime.now(UTC)
        success_template = config.get(ConfigKey.ADD_SUCCESS_TEXT)
        if success_template:
            roles_str = ", ".join(r.name for r in selected_roles) if selected_roles else "Everyone"
            roles_mention_str = (
                ", ".join(r.mention for r in selected_roles) if selected_roles else "Everyone"
            )
            created_at_str = now.strftime("%Y-%m-%d %H:%M")
            created_at_unix = int(now.timestamp())
            created_at_relative = f"<t:{created_at_unix}:R>"

            success_msg = format_message(
                success_template,
                name=name,
                hex=hex_display,
                city=city,
                code=code,
                roles=roles_str,
                roles_mention=roles_mention_str,
                creator=member.display_name,
                creator_mention=member.mention,
                created_at=created_at_str,
                created_at_relative=created_at_relative,
            )
            await interaction.response.send_message(success_msg, ephemeral=True)
        else:
            # Acknowledge interaction without visible message
            await interaction.response.defer(ephemeral=True)

        # Send notification if configured
        await self._send_add_notification(
            interaction.guild,
            config,
            name=name,
            hex_display=hex_display,
            city=city,
            code=code,
            roles=selected_roles,
            creator=member,
            created_at=now,
        )

        # Update pinned message if enabled
        await self._update_pinned_message(interaction.guild)

    async def _handle_stockpile_show(
        self,
        interaction: discord.Interaction,
        hex: str | None = None,
        city: str | None = None,
    ) -> None:
        """Handle stockpile show command.

        Args:
            interaction (discord.Interaction): Discord interaction
            hex (str | None): Optional hex filter
            city (str | None): Optional city filter
        """
        if not interaction.guild:
            return

        if not await self._is_cog_enabled(interaction.guild.id):
            await interaction.response.send_message("This feature is not enabled.", ephemeral=True)
            return

        config = await self._get_config(interaction.guild.id)

        # Check if command is used in the correct channel
        if not await self._check_channel(interaction, config):
            return

        member = interaction.user
        if not isinstance(member, discord.Member):
            return

        user_role_ids = [role.id for role in member.roles]

        async with self.bot.database.session() as session:
            service = StockpileService(session=session)
            stockpiles = await service.get_accessible_stockpiles(
                guild_id=interaction.guild.id,
                user_role_ids=user_role_ids,
                hex_key=hex,
                city=city,
            )

        if not stockpiles:
            hex_display = get_hex_display_name(hex) if hex else "all hexes"
            city_display = city or "all cities"

            empty_embed_config = config.get(ConfigKey.SHOW_EMPTY_EMBED)
            if empty_embed_config:
                # Build empty embed
                context = PlaceholderContext(
                    guild=interaction.guild,
                    member=member,
                    extra_data={"hex": hex_display, "city": city_display},
                )
                embed_config = EmbedConfig(**empty_embed_config)
                embed = build_embed(embed_config, context)
                await interaction.response.send_message(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(
                    f"No stockpiles found at **{hex_display}** - **{city_display}**",
                    ephemeral=True,
                )
            return

        if config.get(ConfigKey.SHOW_MODE) == ShowMode.COMPACT:
            await self._send_compact_show(
                interaction=interaction,
                config=config,
                stockpiles=list(stockpiles),
            )
            return

        # Get embed configuration
        location_embed_config = config.get(ConfigKey.SHOW_LOCATION_EMBED)
        if not location_embed_config:
            await interaction.response.send_message("Show command not configured.", ephemeral=True)
            return

        # Get optional header template
        header_template = config.get(ConfigKey.SHOW_HEADER_TEXT)

        # Group stockpiles by location
        grouped = group_stockpiles_by_location(list(stockpiles))

        # Build messages: each location gets optional header + stockpile embeds
        # We'll collect (content, embeds) tuples to send
        messages: list[tuple[str | None, list[discord.Embed]]] = []

        for (hex_key, city_name), location_stockpiles in grouped.items():
            hex_display = get_hex_display_name(hex_key)

            # Build header if configured
            header = None
            if header_template:
                header = format_message(
                    header_template,
                    hex=hex_display,
                    city=city_name,
                    count=len(location_stockpiles),
                )

            # Build embeds for stockpiles at this location
            location_embeds: list[discord.Embed] = []
            for stockpile in location_stockpiles:
                stockpile_data = build_stockpile_placeholder_data(
                    stockpile, hex_display, interaction.guild
                )
                context = PlaceholderContext(
                    guild=interaction.guild,
                    member=member,
                    extra_data=stockpile_data,
                )
                embed_config = EmbedConfig(**location_embed_config)
                embed = build_embed(embed_config, context)
                location_embeds.append(embed)

            # Add to messages (header only on first batch for this location)
            # Split into batches of 10 embeds max
            for i in range(0, len(location_embeds), 10):
                batch = location_embeds[i : i + 10]
                # Only include header on the first batch for this location
                batch_header = header if i == 0 else None
                messages.append((batch_header, batch))

        # Send all messages
        first_message = True
        for header, embeds in messages:
            if first_message:
                await interaction.response.send_message(
                    content=header or "", embeds=embeds, ephemeral=True
                )
                first_message = False
            else:
                await interaction.followup.send(content=header or "", embeds=embeds, ephemeral=True)

    async def _send_compact_show(
        self,
        interaction: discord.Interaction,
        config: dict[str, Any],
        stockpiles: list[Stockpile],
    ) -> None:
        """Answer the show command with a single list embed (compact mode).

        Only name and code per stockpile, optionally grouped under a location
        header, so many stockpiles stay readable in one ephemeral message.

        Args:
            interaction (discord.Interaction): Discord interaction
            config (dict[str, Any]): Cog configuration
            stockpiles (list[Stockpile]): Stockpiles the member may view
        """
        if not interaction.guild:
            return

        item_template = config.get(ConfigKey.SHOW_COMPACT_ITEM_TEXT) or "{name} - `{code}`"
        embed = format_stockpile_list(
            stockpiles,
            config.get(ConfigKey.SHOW_COMPACT_HEADER_TEXT),
            item_template,
            interaction.guild,
            get_hex_display_name,
        )
        if embed is None:
            return
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _handle_stockpile_delete(
        self,
        interaction: discord.Interaction,
        hex: str,
        city: str,
        name: str,
    ) -> None:
        """Handle stockpile delete command.

        Args:
            interaction (discord.Interaction): Discord interaction
            hex (str): Hex key
            city (str): City name
            name (str): Stockpile name
        """
        if not interaction.guild:
            return

        if not await self._is_cog_enabled(interaction.guild.id):
            await interaction.response.send_message("This feature is not enabled.", ephemeral=True)
            return

        config = await self._get_config(interaction.guild.id)

        # Check if command is used in the correct channel
        if not await self._check_channel(interaction, config):
            return

        member = interaction.user
        if not isinstance(member, discord.Member):
            return

        # Check delete permission
        delete_roles = config.get(ConfigKey.DELETE_ROLES) or []
        if not has_any_of_roles(member=member, role_ids=delete_roles):
            await interaction.response.send_message(
                config.get(ConfigKey.NO_PERMISSION_TEXT) or "No permission.",
                ephemeral=True,
            )
            return

        async with self.bot.database.session() as session:
            service = StockpileService(session=session)

            # Holding a delete role is enough: no view-role check, so a
            # stockpile whose view role nobody holds anymore can still be removed
            stockpile = await service.get_by_location_and_name(
                guild_id=interaction.guild.id,
                hex_key=hex,
                city=city,
                name=name,
            )

            if not stockpile:
                await interaction.response.send_message(
                    config.get(ConfigKey.NOT_FOUND_TEXT) or "Not found.",
                    ephemeral=True,
                )
                return

            # Capture stockpile data BEFORE deletion for notification
            stockpile_code = stockpile.code
            stockpile_view_roles = stockpile.view_roles.copy()
            stockpile_created_by = stockpile.created_by
            stockpile_created_at = stockpile.created_at

            # Now delete
            deleted = await service.delete(stockpile.id, interaction.guild.name)
            await session.commit()
        self._name_rows.invalidate(interaction.guild.id)

        if not deleted:
            await interaction.response.send_message(
                config.get(ConfigKey.NOT_FOUND_TEXT) or "Not found.",
                ephemeral=True,
            )
            return

        hex_display = get_hex_display_name(hex)

        # Send success message (if configured)
        success_template = config.get(ConfigKey.DELETE_SUCCESS_TEXT)
        if success_template:
            # Format roles and creator for delete success message
            role_names = []
            for role_id in stockpile_view_roles:
                role = interaction.guild.get_role(role_id)
                role_names.append(role.name if role else f"Unknown({role_id})")
            roles_str = ", ".join(role_names) if role_names else "Everyone"
            roles_mention_str = (
                ", ".join(f"<@&{role_id}>" for role_id in stockpile_view_roles)
                if stockpile_view_roles
                else "Everyone"
            )

            creator_member = interaction.guild.get_member(stockpile_created_by)
            creator_str = (
                creator_member.display_name
                if creator_member
                else f"Unknown({stockpile_created_by})"
            )
            creator_mention_str = f"<@{stockpile_created_by}>"

            created_at_str = stockpile_created_at.strftime("%Y-%m-%d %H:%M")
            created_at_unix = utc_timestamp(stockpile_created_at)
            created_at_relative = f"<t:{created_at_unix}:R>"

            success_msg = format_message(
                success_template,
                name=name,
                hex=hex_display,
                city=city,
                code=stockpile_code,
                roles=roles_str,
                roles_mention=roles_mention_str,
                creator=creator_str,
                creator_mention=creator_mention_str,
                created_at=created_at_str,
                created_at_relative=created_at_relative,
            )
            await interaction.response.send_message(success_msg, ephemeral=True)
        else:
            # Acknowledge interaction without visible message
            await interaction.response.defer(ephemeral=True)

        # Send notification if configured
        await self._send_delete_notification(
            interaction.guild,
            config,
            name=name,
            hex_display=hex_display,
            city=city,
            code=stockpile_code,
            view_role_ids=stockpile_view_roles,
            created_by=stockpile_created_by,
            created_at=stockpile_created_at,
            deleted_by=member,
        )

        # Update pinned message if enabled
        await self._update_pinned_message(interaction.guild)

    async def _handle_stockpile_edit(
        self,
        interaction: discord.Interaction,
        stockpile_name: str,
        code: str,
        hex: str | None = None,
        city: str | None = None,
    ) -> None:
        """Handle stockpile edit command.

        Identifies the stockpile by name. If more than one stockpile shares
        that name (across different locations), hex and city are required
        to disambiguate.

        Args:
            interaction (discord.Interaction): Discord interaction
            stockpile_name (str): Stockpile name to edit
            code (str): New 6-digit access code
            hex (str | None): Hex key, required only to disambiguate
            city (str | None): City name, required only to disambiguate
        """
        if not interaction.guild:
            return

        if not await self._is_cog_enabled(interaction.guild.id):
            await interaction.response.send_message("This feature is not enabled.", ephemeral=True)
            return

        config = await self._get_config(interaction.guild.id)

        # Check if command is used in the correct channel
        if not await self._check_channel(interaction, config):
            return

        member = interaction.user
        if not isinstance(member, discord.Member):
            return

        # Check edit permission
        edit_roles = config.get(ConfigKey.EDIT_ROLES) or []
        if not has_any_of_roles(member=member, role_ids=edit_roles):
            await interaction.response.send_message(
                config.get(ConfigKey.NO_PERMISSION_TEXT) or "No permission.",
                ephemeral=True,
            )
            return

        # Validate new code format
        if not validate_code(code):
            await interaction.response.send_message(
                config.get(ConfigKey.INVALID_CODE_TEXT) or "Invalid code.",
                ephemeral=True,
            )
            return

        async with self.bot.database.session() as session:
            service = StockpileService(session=session)

            # Find stockpile(s) matching the name, narrowing by hex/city if given.
            # Holding an edit role is enough: no view-role check (see delete)
            candidates = list(
                await service.get_all_by_guild_and_name(
                    guild_id=interaction.guild.id,
                    name=stockpile_name,
                )
            )
            if hex is not None or city is not None:
                candidates = [
                    s
                    for s in candidates
                    if (hex is None or s.hex_key == hex) and (city is None or s.city == city)
                ]

            if not candidates:
                await interaction.response.send_message(
                    config.get(ConfigKey.NOT_FOUND_TEXT) or "Not found.",
                    ephemeral=True,
                )
                return

            if len(candidates) > 1:
                ambiguous_template = (
                    config.get(ConfigKey.AMBIGUOUS_STOCKPILE_TEXT)
                    or "Multiple stockpiles named **{name}** exist. Please specify hex and city."
                )
                await interaction.response.send_message(
                    format_message(ambiguous_template, name=stockpile_name),
                    ephemeral=True,
                )
                return

            stockpile = candidates[0]

            stockpile_hex_key = stockpile.hex_key
            stockpile_city = stockpile.city
            stockpile_view_roles = stockpile.view_roles.copy()
            stockpile_created_by = stockpile.created_by
            stockpile_created_at = stockpile.created_at

            updated = await service.update_code(
                stockpile_id=stockpile.id,
                code=code,
                guild_name=interaction.guild.name,
            )
            await session.commit()
        self._name_rows.invalidate(interaction.guild.id)

        if not updated:
            await interaction.response.send_message(
                config.get(ConfigKey.NOT_FOUND_TEXT) or "Not found.",
                ephemeral=True,
            )
            return

        hex_display = get_hex_display_name(stockpile_hex_key)

        # Send success message (if configured)
        success_template = config.get(ConfigKey.EDIT_SUCCESS_TEXT)
        if success_template:
            role_names = []
            for role_id in stockpile_view_roles:
                role = interaction.guild.get_role(role_id)
                role_names.append(role.name if role else f"Unknown({role_id})")
            roles_str = ", ".join(role_names) if role_names else "Everyone"
            roles_mention_str = (
                ", ".join(f"<@&{role_id}>" for role_id in stockpile_view_roles)
                if stockpile_view_roles
                else "Everyone"
            )

            creator_member = interaction.guild.get_member(stockpile_created_by)
            creator_str = (
                creator_member.display_name
                if creator_member
                else f"Unknown({stockpile_created_by})"
            )
            creator_mention_str = f"<@{stockpile_created_by}>"

            created_at_str = stockpile_created_at.strftime("%Y-%m-%d %H:%M")
            created_at_unix = utc_timestamp(stockpile_created_at)
            created_at_relative = f"<t:{created_at_unix}:R>"

            success_msg = format_message(
                success_template,
                name=stockpile_name,
                hex=hex_display,
                city=stockpile_city,
                code=code,
                roles=roles_str,
                roles_mention=roles_mention_str,
                creator=creator_str,
                creator_mention=creator_mention_str,
                created_at=created_at_str,
                created_at_relative=created_at_relative,
            )
            await interaction.response.send_message(success_msg, ephemeral=True)
        else:
            # Acknowledge interaction without visible message
            await interaction.response.defer(ephemeral=True)

        # Send notification if configured
        await self._send_edit_notification(
            interaction.guild,
            config,
            name=stockpile_name,
            hex_display=hex_display,
            city=stockpile_city,
            code=code,
            view_role_ids=stockpile_view_roles,
            created_by=stockpile_created_by,
            created_at=stockpile_created_at,
            edited_by=member,
        )

        # Update pinned message if enabled
        await self._update_pinned_message(interaction.guild)


async def setup(bot: DiscordBot) -> None:
    """Load the stockpile cog.

    Args:
        bot (DiscordBot): Bot instance
    """
    get_config_schema_service().register_schema(STOCKPILE_CONFIG_SCHEMA)
    await bot.add_cog(StockpileCog(bot))
    logger.info("StockpileCog loaded")


async def teardown(bot: DiscordBot) -> None:
    """Unload the stockpile cog.

    Args:
        bot (DiscordBot): Bot instance
    """
    cog = bot.get_cog("StockpileCog")
    if cog and isinstance(cog, StockpileCog):
        for guild_id in list(cog._registered_commands.keys()):
            guild = bot.get_guild(guild_id)
            if guild:
                await cog._unregister_guild_commands(guild)
    get_config_schema_service().unregister_schema(COG_NAME)
    logger.info("StockpileCog unloaded")
