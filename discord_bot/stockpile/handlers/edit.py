"""Handler of the stockpile edit command."""

import discord

from discord_bot.common.utils import get_hex_display_name
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.formatters import format_message, validate_code
from discord_bot.stockpile.handlers.common import (
    answer_not_found,
    authorize_command,
    format_stored_stockpile_message,
)
from discord_bot.stockpile.models import Stockpile
from discord_bot.stockpile.notifications import send_edit_notification
from discord_bot.stockpile.service import StockpileService


def _matching_location(
    *,
    candidates: list[Stockpile],
    hex: str | None,
    city: str | None,
) -> list[Stockpile]:
    """Narrow the stockpiles sharing a name by the optional hex and city.

    Args:
        candidates (list[Stockpile]): Stockpiles with the requested name
        hex (str | None): Hex key, when given
        city (str | None): City name, when given

    Returns:
        list[Stockpile]: Candidates at the given location
    """
    if hex is None and city is None:
        return candidates
    return [
        s
        for s in candidates
        if (hex is None or s.hex_key == hex) and (city is None or s.city == city)
    ]


async def handle_stockpile_edit(
    *,
    cog: StockpileCogHandlers,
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
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        stockpile_name (str): Stockpile name to edit
        code (str): New 6-digit access code
        hex (str | None): Hex key, required only to disambiguate
        city (str | None): City name, required only to disambiguate
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.EDIT_ROLES
    )
    if authorized is None or interaction.guild is None:
        return
    config, member = authorized
    guild = interaction.guild

    if not validate_code(code):
        await interaction.response.send_message(
            config.get(ConfigKey.INVALID_CODE_TEXT) or "Invalid code.",
            ephemeral=True,
        )
        return

    async with cog.bot.database.session() as session:
        service = StockpileService(session=session)

        # Holding an edit role is enough: no view-role check (see delete)
        candidates = _matching_location(
            candidates=list(
                await service.get_all_by_guild_and_name(guild_id=guild.id, name=stockpile_name)
            ),
            hex=hex,
            city=city,
        )
        if not candidates:
            await answer_not_found(interaction=interaction, config=config)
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
            guild_name=guild.name,
        )
        await session.commit()
    cog._name_rows.invalidate(guild.id)

    if not updated:
        await answer_not_found(interaction=interaction, config=config)
        return

    hex_display = get_hex_display_name(stockpile_hex_key)

    success_template = config.get(ConfigKey.EDIT_SUCCESS_TEXT)
    if success_template:
        success_msg = format_stored_stockpile_message(
            template=success_template,
            guild=guild,
            name=stockpile_name,
            hex_display=hex_display,
            city=stockpile_city,
            code=code,
            view_role_ids=stockpile_view_roles,
            created_by=stockpile_created_by,
            created_at=stockpile_created_at,
        )
        await interaction.response.send_message(success_msg, ephemeral=True)
    else:
        # Acknowledge interaction without visible message
        await interaction.response.defer(ephemeral=True)

    await send_edit_notification(
        guild=guild,
        config=config,
        name=stockpile_name,
        hex_display=hex_display,
        city=stockpile_city,
        code=code,
        view_role_ids=stockpile_view_roles,
        created_by=stockpile_created_by,
        created_at=stockpile_created_at,
        edited_by=member,
    )

    await cog._update_pinned_message(guild)
