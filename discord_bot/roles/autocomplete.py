"""Autocomplete for the panel name option of the roles commands."""

import discord
from discord import app_commands

from discord_bot.roles.cog_protocol import RolesCogHandlers
from discord_bot.roles.service import ReactionRolesService

# Discord shows at most this many autocomplete choices
_MAX_CHOICES = 25


async def panel_autocomplete(
    *, cog: RolesCogHandlers, interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    """Suggest the guild's panel names matching the typed text.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        current (str): Current input value.

    Returns:
        list[app_commands.Choice[str]]: Matching panel choices.
    """
    if not interaction.guild:
        return []

    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)
        names = await service.get_panel_names(interaction.guild.id)

    current_lower = current.lower()
    choices = [
        app_commands.Choice(name=name, value=name)
        for name in names
        if current_lower in name.lower()
    ]
    return choices[:_MAX_CHOICES]
