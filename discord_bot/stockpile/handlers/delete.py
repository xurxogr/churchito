"""Handler of the stockpile delete command."""

import discord

from discord_bot.common.utils import get_hex_display_name
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.handlers.common import (
    answer_not_found,
    authorize_command,
    format_stored_stockpile_message,
)
from discord_bot.stockpile.notifications import send_delete_notification
from discord_bot.stockpile.service import StockpileService


async def handle_stockpile_delete(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    hex: str,
    city: str,
    name: str,
) -> None:
    """Handle stockpile delete command.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        hex (str): Hex key
        city (str): City name
        name (str): Stockpile name
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.DELETE_ROLES
    )
    if authorized is None or interaction.guild is None:
        return
    config, member = authorized
    guild = interaction.guild

    async with cog.bot.database.session() as session:
        service = StockpileService(session=session)

        # Holding a delete role is enough: no view-role check, so a
        # stockpile whose view role nobody holds anymore can still be removed
        stockpile = await service.get_by_location_and_name(
            guild_id=guild.id,
            hex_key=hex,
            city=city,
            name=name,
        )
        if not stockpile:
            await answer_not_found(interaction=interaction, config=config)
            return

        # Capture stockpile data BEFORE deletion for the messages
        stockpile_code = stockpile.code
        stockpile_view_roles = stockpile.view_roles.copy()
        stockpile_created_by = stockpile.created_by
        stockpile_created_at = stockpile.created_at

        deleted = await service.delete(stockpile_id=stockpile.id, guild_name=guild.name)
        await session.commit()
    cog._name_rows.invalidate(guild.id)

    if not deleted:
        await answer_not_found(interaction=interaction, config=config)
        return

    hex_display = get_hex_display_name(hex)

    success_template = config.get(ConfigKey.DELETE_SUCCESS_TEXT)
    if success_template:
        success_msg = format_stored_stockpile_message(
            template=success_template,
            guild=guild,
            name=name,
            hex_display=hex_display,
            city=city,
            code=stockpile_code,
            view_role_ids=stockpile_view_roles,
            created_by=stockpile_created_by,
            created_at=stockpile_created_at,
        )
        await interaction.response.send_message(success_msg, ephemeral=True)
    else:
        # Acknowledge interaction without visible message
        await interaction.response.defer(ephemeral=True)

    await send_delete_notification(
        guild=guild,
        config=config,
        name=name,
        hex_display=hex_display,
        city=city,
        code=stockpile_code,
        view_role_ids=stockpile_view_roles,
        created_by=stockpile_created_by,
        created_at=stockpile_created_at,
        deleted_by=member,
    )

    await cog._update_pinned_message(guild)
