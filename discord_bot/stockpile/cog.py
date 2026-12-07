"""Stockpile management cog.

The cog keeps the per-guild command registration and the state the
commands share; the command bodies, autocompletes, notifications and the
pinned board live in sibling modules that receive the cog through
``StockpileCogHandlers``.
"""

import logging
from typing import Any, override

import discord
from discord import app_commands
from discord.ext import commands

from discord_bot.bot import DiscordBot
from discord_bot.common.cogs import GuildCommandCog
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.utils import KeyedLocks, choose_command_name
from discord_bot.common.utils.ttl_cache import TTLCache
from discord_bot.stockpile import autocomplete, pinned
from discord_bot.stockpile.config import COG_NAME, STOCKPILE_CONFIG_SCHEMA
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.handlers import (
    handle_stockpile_add,
    handle_stockpile_clear,
    handle_stockpile_delete,
    handle_stockpile_edit,
    handle_stockpile_show,
)
from discord_bot.stockpile.service import StockpileNameRow, StockpileService

logger = logging.getLogger(__name__)

# Discord fires an autocomplete request per keystroke; the guild's name rows
# are kept this long so one typed name costs one query instead of one per key
_NAME_ROWS_TTL_SECONDS = 10.0


# Command key -> (config key holding the name, default name, description)
STOCKPILE_COMMANDS: dict[str, tuple[str, str, str]] = {
    "add": (ConfigKey.ADD_COMMAND_NAME, "stockpile_add", "Add a new stockpile"),
    "show": (ConfigKey.SHOW_COMMAND_NAME, "stockpile_show", "Show stockpiles"),
    "delete": (ConfigKey.DELETE_COMMAND_NAME, "stockpile_delete", "Delete a stockpile"),
    "edit": (ConfigKey.EDIT_COMMAND_NAME, "stockpile_edit", "Edit a stockpile's code"),
    "clear": (ConfigKey.CLEAR_COMMAND_NAME, "stockpile_clear", "Delete every stockpile"),
}


class StockpileCog(GuildCommandCog):
    """Cog for stockpile management."""

    command_registration_keys = frozenset(
        {
            ConfigKey.ADD_COMMAND_NAME,
            ConfigKey.SHOW_COMMAND_NAME,
            ConfigKey.DELETE_COMMAND_NAME,
            ConfigKey.EDIT_COMMAND_NAME,
            ConfigKey.CLEAR_COMMAND_NAME,
            ConfigKey.COMMAND_CHANNEL,
        }
    )

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the stockpile cog.

        Args:
            bot (DiscordBot): Bot instance
        """
        super().__init__(bot=bot, cog_name=COG_NAME, label="stockpile")
        # Per-guild locks so overlapping add commands cannot both create a
        # stockpile with the same name (names are only unique app-side)
        self._creation_locks = KeyedLocks()
        # Per-guild locks so overlapping commands replace the pinned message
        # one at a time: both would otherwise delete the same stored ID and
        # leave the extra message they post orphaned in the channel
        self._pinned_locks = KeyedLocks()
        # Name/location/view-role rows per guild for the name autocompletes,
        # dropped after every stockpile write the cog performs
        self._name_rows: TTLCache[int, list[StockpileNameRow]] = TTLCache(
            ttl_seconds=_NAME_ROWS_TTL_SECONDS
        )

    # ===== DYNAMIC COMMAND REGISTRATION =====

    @override
    async def _register_guild_commands(self, guild: discord.Guild) -> None:
        """Register stockpile commands for a guild.

        Args:
            guild (discord.Guild): Discord guild
        """
        config = await self._config_if_enabled(guild)
        if config is None:
            return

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
                guild=guild,
                key=key,
                name=config.get(name_key, default_name),
                description=description,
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
            "clear": self._create_clear_command,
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
                interaction=interaction,
                hex=hex,
                city=city,
                name=stockpile_name,
                code=code,
                role1=role1,
                role2=role2,
                role3=role3,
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
            await self._handle_stockpile_show(interaction=interaction, hex=hex, city=city)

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
            await self._handle_stockpile_delete(
                interaction=interaction, hex=hex, city=city, name=stockpile_name
            )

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
            await self._handle_stockpile_edit(
                interaction=interaction,
                stockpile_name=stockpile_name,
                code=code,
                hex=hex,
                city=city,
            )

        return stockpile_edit_cmd

    def _create_clear_command(
        self, name: str, description: str
    ) -> app_commands.Command[Any, Any, Any]:
        """Create the stockpile_clear command.

        Args:
            name (str): Command name
            description (str): Command description

        Returns:
            app_commands.Command: The command
        """

        @app_commands.command(name=name, description=description)
        async def stockpile_clear_cmd(interaction: discord.Interaction) -> None:
            await self._handle_stockpile_clear(interaction)

        return stockpile_clear_cmd

    # ===== LIFECYCLE =====

    @override
    async def _start(self) -> None:
        """Register stockpile commands in every guild, sync them and restore pinned messages."""
        await super()._start()

        # Restore pinned messages for all guilds
        for guild in self.bot.guilds:
            try:
                await self._update_pinned_message(guild)
            except Exception as e:
                logger.error(f"[{guild.name}] Error restoring pinned message: {e}")

    # ===== EVENT LISTENERS =====

    @override
    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop guild commands, cached config and the autocomplete rows.

        Args:
            guild (discord.Guild): Guild the bot left.
        """
        await super().on_guild_remove(guild)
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

    @override
    async def on_config_changed(self, guild: discord.Guild, keys: list[str]) -> None:
        """Re-register the commands and refresh the pinned message as needed.

        Args:
            guild (discord.Guild): Guild where configuration changed
            keys (list[str]): List of configuration keys that changed

        Raises:
            CommandSyncError: If Discord rejects the command sync.
        """
        await super().on_config_changed(guild=guild, keys=keys)
        keys_set = set(keys)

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

    @override
    async def on_cog_toggled(self, guild: discord.Guild, enabled: bool) -> None:
        """Register or remove the commands, then create or delete the pinned message.

        Args:
            guild (discord.Guild): Guild where state changed
            enabled (bool): True if enabled, False if disabled

        Raises:
            CommandSyncError: If Discord rejects the command sync.
        """
        await super().on_cog_toggled(guild=guild, enabled=enabled)
        if enabled:
            await self._update_pinned_message(guild)
        else:
            await self._delete_pinned_message(guild)

    # ===== PINNED MESSAGE =====

    async def _update_pinned_message(self, guild: discord.Guild) -> None:
        """Repost the pinned stockpile board of a guild.

        Args:
            guild (discord.Guild): Guild to update pinned message for
        """
        await pinned.update_pinned_message(cog=self, guild=guild)

    async def _delete_pinned_message(self, guild: discord.Guild) -> None:
        """Delete the pinned stockpile board of a guild.

        Args:
            guild (discord.Guild): Guild to delete pinned message for
        """
        await pinned.delete_pinned_message(cog=self, guild=guild)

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

    # ===== AUTOCOMPLETE HANDLERS =====

    async def role1_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for first role selection.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching role choices
        """
        return await autocomplete.role_autocomplete(
            cog=self, interaction=interaction, current=current
        )

    async def role2_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for second role selection, excluding role1.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching role choices
        """
        return await autocomplete.role_autocomplete(
            cog=self, interaction=interaction, current=current, exclude_params=("role1",)
        )

    async def role3_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for third role selection, excluding role1 and role2.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching role choices
        """
        return await autocomplete.role_autocomplete(
            cog=self, interaction=interaction, current=current, exclude_params=("role1", "role2")
        )

    async def hex_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for hex selection.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching hex choices
        """
        return await autocomplete.hex_autocomplete(interaction=interaction, current=current)

    async def city_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for city selection, filtered by selected hex.

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching city choices
        """
        return await autocomplete.city_autocomplete(interaction=interaction, current=current)

    async def stockpile_name_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for stockpile name (for delete command).

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching stockpile name choices
        """
        return await autocomplete.stockpile_name_autocomplete(
            cog=self, interaction=interaction, current=current
        )

    async def edit_stockpile_name_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        """Autocomplete for stockpile name (for edit command).

        Args:
            interaction (discord.Interaction): Discord interaction
            current (str): Current input value

        Returns:
            list[app_commands.Choice[str]]: Matching stockpile name choices
        """
        return await autocomplete.edit_stockpile_name_autocomplete(
            cog=self, interaction=interaction, current=current
        )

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
        await handle_stockpile_add(
            cog=self,
            interaction=interaction,
            hex=hex,
            city=city,
            name=name,
            code=code,
            role1=role1,
            role2=role2,
            role3=role3,
        )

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
        await handle_stockpile_show(cog=self, interaction=interaction, hex=hex, city=city)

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
        await handle_stockpile_delete(
            cog=self, interaction=interaction, hex=hex, city=city, name=name
        )

    async def _handle_stockpile_edit(
        self,
        interaction: discord.Interaction,
        stockpile_name: str,
        code: str,
        hex: str | None = None,
        city: str | None = None,
    ) -> None:
        """Handle stockpile edit command.

        Args:
            interaction (discord.Interaction): Discord interaction
            stockpile_name (str): Stockpile name to edit
            code (str): New 6-digit access code
            hex (str | None): Hex key, required only to disambiguate
            city (str | None): City name, required only to disambiguate
        """
        await handle_stockpile_edit(
            cog=self,
            interaction=interaction,
            stockpile_name=stockpile_name,
            code=code,
            hex=hex,
            city=city,
        )

    async def _handle_stockpile_clear(self, interaction: discord.Interaction) -> None:
        """Handle stockpile clear command.

        Args:
            interaction (discord.Interaction): Discord interaction
        """
        await handle_stockpile_clear(cog=self, interaction=interaction)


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
