"""Wars cog: marks when a war starts and ends for a guild.

The cog owns the per-guild command registration and the guild locks; the
work is done by the ``handlers`` modules, which receive the cog through the
``WarsCogHandlers`` protocol. Other cogs learn about wars through the
``WAR_STARTED`` / ``WAR_ENDED`` events and the ``WarService``.
"""

import logging
from typing import override

import discord
from discord import app_commands

from discord_bot.bot import DiscordBot
from discord_bot.common.cogs import GuildCommandCog
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.utils import KeyedLocks, choose_command_name
from discord_bot.wars.config import (
    COG_NAME,
    DEFAULT_COMMAND_NAME,
    WARS_CONFIG_SCHEMA,
    ConfigKey,
)
from discord_bot.wars.handlers import handle_end, handle_start, handle_status
from discord_bot.wars.models import FACTION_MAX_LENGTH, WAR_NAME_MAX_LENGTH

logger = logging.getLogger(__name__)

FACTION_CHOICES = [
    app_commands.Choice(name="Colonial", value="Colonial"),
    app_commands.Choice(name="Warden", value="Warden"),
]


class WarsCog(GuildCommandCog):
    """Cog with the ``/war start``, ``/war end`` and ``/war status`` commands."""

    command_registration_keys = frozenset({ConfigKey.COMMAND_NAME})

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the wars cog.

        Args:
            bot (DiscordBot): Bot instance.
        """
        super().__init__(bot=bot, cog_name=COG_NAME, label="wars")
        # One lock per guild so start/end never race each other
        self._guild_locks = KeyedLocks()

    # ===== DYNAMIC COMMAND REGISTRATION =====

    @override
    async def _register_guild_commands(self, guild: discord.Guild) -> None:
        """Register the war command group for a guild.

        Args:
            guild (discord.Guild): Discord guild.
        """
        config = await self._config_if_enabled(guild)
        if config is None:
            return
        old_name = self._registered_commands.get(guild.id, {}).get(ConfigKey.COMMAND_NAME)
        name = choose_command_name(
            tree=self.bot.tree,
            guild=guild,
            configured=config.get(ConfigKey.COMMAND_NAME),
            default=DEFAULT_COMMAND_NAME,
            current=old_name,
        )
        if name is None or name == old_name:
            return

        group = app_commands.Group(
            name=name,
            description="Start, end and check the current war",
            guild_ids=[guild.id],
        )
        if old_name:
            await self._unregister_guild_commands(guild)

        self._add_start_command(group)
        self._add_end_command(group)
        self._add_status_command(group)

        self.bot.tree.add_command(group, guild=guild)
        self._registered_commands[guild.id] = {ConfigKey.COMMAND_NAME: name}
        logger.info(f"[{guild.name}] War commands registered as /{name}")

    def _add_start_command(self, group: app_commands.Group) -> None:
        """Add the ``start`` subcommand to the group.

        Args:
            group (app_commands.Group): War command group.
        """

        @group.command(name="start", description="Start a new war")
        @app_commands.describe(
            name="War name (e.g. War 120)",
            number="Official war number",
            faction="Faction the regiment fights for",
        )
        @app_commands.choices(faction=FACTION_CHOICES)
        async def start_cmd(
            interaction: discord.Interaction,
            name: app_commands.Range[str, 1, WAR_NAME_MAX_LENGTH],
            number: app_commands.Range[int, 1] | None = None,
            faction: app_commands.Range[str, 1, FACTION_MAX_LENGTH] | None = None,
        ) -> None:
            await self._handle_start(
                interaction=interaction, name=name, number=number, faction=faction
            )

    def _add_end_command(self, group: app_commands.Group) -> None:
        """Add the ``end`` subcommand to the group.

        Args:
            group (app_commands.Group): War command group.
        """

        @group.command(name="end", description="End the active war")
        @app_commands.describe(winner="Faction that won the war")
        @app_commands.choices(winner=FACTION_CHOICES)
        async def end_cmd(
            interaction: discord.Interaction,
            winner: app_commands.Range[str, 1, FACTION_MAX_LENGTH] | None = None,
        ) -> None:
            await self._handle_end(interaction=interaction, winner_faction=winner)

    def _add_status_command(self, group: app_commands.Group) -> None:
        """Add the ``status`` subcommand to the group.

        Args:
            group (app_commands.Group): War command group.
        """

        @group.command(name="status", description="Show the active war")
        async def status_cmd(interaction: discord.Interaction) -> None:
            await self._handle_status(interaction=interaction)

    # ===== COMMAND HANDLERS (see wars.handlers) =====

    async def _handle_start(
        self,
        *,
        interaction: discord.Interaction,
        name: str,
        number: int | None,
        faction: str | None,
    ) -> None:
        """Start a war.

        Args:
            interaction (discord.Interaction): Discord interaction.
            name (str): War name.
            number (int | None): Official war number.
            faction (str | None): Faction the regiment fights for.
        """
        await handle_start(
            cog=self, interaction=interaction, name=name, number=number, faction=faction
        )

    async def _handle_end(
        self, *, interaction: discord.Interaction, winner_faction: str | None
    ) -> None:
        """End the active war.

        Args:
            interaction (discord.Interaction): Discord interaction.
            winner_faction (str | None): Faction that won.
        """
        await handle_end(cog=self, interaction=interaction, winner_faction=winner_faction)

    async def _handle_status(self, *, interaction: discord.Interaction) -> None:
        """Show the active war.

        Args:
            interaction (discord.Interaction): Discord interaction.
        """
        await handle_status(cog=self, interaction=interaction)


async def setup(bot: DiscordBot) -> None:
    """Load the wars cog.

    Args:
        bot (DiscordBot): Bot instance.
    """
    get_config_schema_service().register_schema(WARS_CONFIG_SCHEMA)
    await bot.add_cog(WarsCog(bot))
    logger.info("WarsCog loaded")


async def teardown(bot: DiscordBot) -> None:
    """Unload the wars cog.

    Args:
        bot (DiscordBot): Bot instance.
    """
    cog = bot.get_cog("WarsCog")
    if isinstance(cog, WarsCog):
        await cog._unregister_all_guild_commands()
    get_config_schema_service().unregister_schema(COG_NAME)
    logger.info("WarsCog unloaded")
