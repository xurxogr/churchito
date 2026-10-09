"""Handler of the ``status`` subcommand: shows the active war, if any."""

from datetime import UTC, datetime

import discord

from discord_bot.wars.cog_protocol import WarsCogHandlers
from discord_bot.wars.config import ConfigKey
from discord_bot.wars.formatters import build_war_context, format_message
from discord_bot.wars.handlers.common import authorize_command
from discord_bot.wars.service import WarService


async def handle_status(*, cog: WarsCogHandlers, interaction: discord.Interaction) -> None:
    """Answer with the active war of the guild, or say there is none.

    Anyone in the guild may run it; no role check applies.

    Args:
        cog (WarsCogHandlers): Wars cog.
        interaction (discord.Interaction): Discord interaction.
    """
    authorized = await authorize_command(cog=cog, interaction=interaction, roles_key=None)
    if authorized is None:
        return
    config, _member, guild = authorized
    now = datetime.now(UTC)

    async with cog.bot.database.session() as session:
        war = await WarService(session).get_active_war(guild.id)
        context = build_war_context(war=war, guild=guild, now=now) if war else None

    if context is None:
        text = config.get(ConfigKey.STATUS_NONE_TEXT) or "There is no active war."
    else:
        text = format_message(config.get(ConfigKey.STATUS_ACTIVE_TEXT), **context)
    await interaction.response.send_message(text, ephemeral=True)
