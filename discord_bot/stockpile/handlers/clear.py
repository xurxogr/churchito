"""Handler of the stockpile clear command: deletes every stockpile of the guild."""

import logging
from typing import Any

import discord

from discord_bot.stockpile.clear_view import ClearConfirmView
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.formatters import format_message
from discord_bot.stockpile.handlers.common import authorize_command
from discord_bot.stockpile.notifications import send_clear_notification
from discord_bot.stockpile.service import StockpileService

logger = logging.getLogger(__name__)

# Seconds the confirm/cancel buttons stay usable
CONFIRM_TIMEOUT_SECONDS = 60.0

_DEFAULT_SUCCESS_TEXT = "Deleted **{count}** stockpiles."
_DEFAULT_CANCELLED_TEXT = "Cancelled. No stockpile was deleted."


async def delete_guild_stockpiles(*, cog: StockpileCogHandlers, guild: discord.Guild) -> int:
    """Delete every stockpile of a guild and drop the cached name rows.

    Serialized with the add command so a stockpile created at the same
    moment is either deleted too or created after the deletion.
    The pinned board is left for the caller to refresh.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild (discord.Guild): Guild to clear

    Returns:
        int: Number of stockpiles deleted
    """
    async with (
        cog._creation_locks.acquire(guild.id),
        cog.bot.database.session() as session,
    ):
        service = StockpileService(session=session)
        deleted = await service.delete_all_for_guild(guild_id=guild.id, guild_name=guild.name)
        await session.commit()
    cog._name_rows.invalidate(guild.id)
    return deleted


async def handle_stockpile_clear(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
) -> None:
    """Ask for confirmation, then delete every stockpile of the guild.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.CLEAR_ROLES
    )
    if authorized is None or interaction.guild is None:
        return
    config, member = authorized
    guild = interaction.guild

    async with cog.bot.database.session() as session:
        count = await StockpileService(session=session).count_for_guild(guild.id)

    if count == 0:
        await interaction.response.send_message(
            config.get(ConfigKey.CLEAR_EMPTY_TEXT) or "There are no stockpiles to delete.",
            ephemeral=True,
        )
        return

    async def on_confirm(button_interaction: discord.Interaction) -> None:
        await _confirm_clear(
            cog=cog,
            interaction=button_interaction,
            config=config,
            member=member,
            guild=guild,
        )

    view = ClearConfirmView(
        confirm_label=config.get(ConfigKey.CLEAR_CONFIRM_BUTTON_TEXT) or "Delete all",
        cancel_label=config.get(ConfigKey.CLEAR_CANCEL_BUTTON_TEXT) or "Cancel",
        cancelled_text=config.get(ConfigKey.CLEAR_CANCELLED_TEXT) or _DEFAULT_CANCELLED_TEXT,
        on_confirm=on_confirm,
        timeout=CONFIRM_TIMEOUT_SECONDS,
    )
    question = format_message(config.get(ConfigKey.CLEAR_CONFIRM_TEXT), count=count) or (
        f"Delete all {count} stockpiles?"
    )
    await interaction.response.send_message(question, view=view, ephemeral=True)
    view.origin = interaction


async def _confirm_clear(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    config: dict[str, Any],
    member: discord.Member,
    guild: discord.Guild,
) -> None:
    """Delete everything, answer, notify the channel and refresh the board.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Interaction of the confirm button
        config (dict[str, Any]): Cog configuration
        member (discord.Member): Member who ran the command
        guild (discord.Guild): Guild to clear
    """
    deleted = await delete_guild_stockpiles(cog=cog, guild=guild)
    logger.info(f"[{guild.name}] {member.id} deleted all stockpiles ({deleted})")

    success = format_message(
        config.get(ConfigKey.CLEAR_SUCCESS_TEXT) or _DEFAULT_SUCCESS_TEXT, count=deleted
    )
    await interaction.response.edit_message(content=success, view=None)

    if deleted == 0:
        return
    await send_clear_notification(guild=guild, config=config, count=deleted, cleared_by=member)
    await cog._update_pinned_message(guild)
