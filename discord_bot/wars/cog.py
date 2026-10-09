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
from discord_bot.common.enums.faction import Faction
from discord_bot.common.enums.game import GAME_KEY, Game
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import KeyedLocks, choose_command_name
from discord_bot.wars.config import (
    COG_NAME,
    DEFAULT_COMMAND_NAME,
    WARS_CONFIG_SCHEMA,
    ConfigKey,
)
from discord_bot.wars.dates import WAR_DATE_FORMAT_HINT
from discord_bot.wars.handlers import handle_end, handle_start, handle_status
from discord_bot.wars.models import FACTION_MAX_LENGTH

logger = logging.getLogger(__name__)


def faction_choices(game: Game) -> list[app_commands.Choice[str]]:
    """The winner choices of ``/war end`` for a guild playing ``game``.

    Args:
        game (Game): Game the guild plays

    Returns:
        list[app_commands.Choice[str]]: One choice per faction of the game
    """
    return [
        app_commands.Choice(name=faction.value, value=faction.value)
        for faction in Faction.for_game(game)
    ]


DATE_ARGUMENT_MAX_LENGTH = 16  # "YYYY-MM-DD HH:MM"


class WarsCog(GuildCommandCog):
    """Cog with the ``/war start``, ``/war end`` and ``/war status`` commands."""

    # The game decides the winner choices, so changing it rebuilds the group
    command_registration_keys = frozenset({ConfigKey.COMMAND_NAME, GAME_KEY})

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the wars cog.

        Args:
            bot (DiscordBot): Bot instance.
        """
        super().__init__(bot=bot, cog_name=COG_NAME, label="wars")
        # One lock per guild so start/end never race each other
        self._guild_locks = KeyedLocks()
        # Game each guild's group was built for (its factions are the command choices)
        self._registered_games: dict[int, Game] = {}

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
        game = await self._get_game(guild.id)
        name = choose_command_name(
            tree=self.bot.tree,
            guild=guild,
            configured=config.get(ConfigKey.COMMAND_NAME),
            default=DEFAULT_COMMAND_NAME,
            current=old_name,
        )
        if name is None or (name == old_name and game == self._registered_games.get(guild.id)):
            return

        group = app_commands.Group(
            name=name,
            description="Start, end and check the current war",
            guild_ids=[guild.id],
        )
        if old_name:
            await self._unregister_guild_commands(guild)

        self._add_start_command(group=group, game=game)
        self._add_end_command(group=group, game=game)
        self._add_status_command(group)

        self.bot.tree.add_command(group, guild=guild)
        self._registered_commands[guild.id] = {ConfigKey.COMMAND_NAME: name}
        self._registered_games[guild.id] = game
        logger.info(f"[{guild.name}] War commands registered as /{name} ({game})")

    async def _get_game(self, guild_id: int) -> Game:
        """Read the game the guild plays.

        Args:
            guild_id (int): Guild ID.

        Returns:
            Game: The guild's game.
        """
        async with self.bot.database.session() as session:
            return await ConfigService(session).get_game(guild_id)

    def _add_start_command(self, *, group: app_commands.Group, game: Game) -> None:
        """Add the ``start`` subcommand to the group.

        Args:
            group (app_commands.Group): War command group.
            game (Game): Game the guild plays; its factions are the faction choices.
        """

        @group.command(name="start", description="Start a new war")
        @app_commands.describe(
            number="Official war number (must be above the last recorded war)",
            faction="Faction the guild plays in this war",
            date=f"Start date, {WAR_DATE_FORMAT_HINT}; defaults to now",
        )
        @app_commands.choices(faction=faction_choices(game))
        async def start_cmd(
            interaction: discord.Interaction,
            number: app_commands.Range[int, 1],
            faction: app_commands.Range[str, 1, FACTION_MAX_LENGTH],
            date: app_commands.Range[str, 1, DATE_ARGUMENT_MAX_LENGTH] | None = None,
        ) -> None:
            await self._handle_start(
                interaction=interaction, number=number, faction=faction, date=date
            )

    def _add_end_command(self, *, group: app_commands.Group, game: Game) -> None:
        """Add the ``end`` subcommand to the group.

        Args:
            group (app_commands.Group): War command group.
            game (Game): Game the guild plays; its factions are the winner choices.
        """

        @group.command(name="end", description="End the active war")
        @app_commands.describe(
            winner="Faction that won the war",
            date=f"End date, {WAR_DATE_FORMAT_HINT}; defaults to now",
        )
        @app_commands.choices(winner=faction_choices(game))
        async def end_cmd(
            interaction: discord.Interaction,
            winner: app_commands.Range[str, 1, FACTION_MAX_LENGTH],
            date: app_commands.Range[str, 1, DATE_ARGUMENT_MAX_LENGTH] | None = None,
        ) -> None:
            await self._handle_end(interaction=interaction, winner_faction=winner, date=date)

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
        self, *, interaction: discord.Interaction, number: int, faction: str, date: str | None
    ) -> None:
        """Start a war.

        Args:
            interaction (discord.Interaction): Discord interaction.
            number (int): Official war number.
            faction (str): Faction the guild plays in this war.
            date (str | None): Start date as typed, or None for now.
        """
        await handle_start(
            cog=self, interaction=interaction, number=number, faction=faction, date=date
        )

    async def _handle_end(
        self, *, interaction: discord.Interaction, winner_faction: str, date: str | None
    ) -> None:
        """End the active war.

        Args:
            interaction (discord.Interaction): Discord interaction.
            winner_faction (str): Faction that won.
            date (str | None): End date as typed, or None for now.
        """
        await handle_end(
            cog=self, interaction=interaction, winner_faction=winner_faction, date=date
        )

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
