"""Handler of the stockpile show command."""

from typing import Any

import discord

from discord_bot.common.schemas.embed_section import EmbedConfig
from discord_bot.common.services.embed_builder import PlaceholderContext, build_embed
from discord_bot.common.utils import get_hex_display_name
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey, ShowMode
from discord_bot.stockpile.formatters import (
    build_stockpile_placeholder_data,
    format_message,
    format_stockpile_list,
    group_stockpiles_by_location,
)
from discord_bot.stockpile.handlers.common import authorize_command
from discord_bot.stockpile.models import Stockpile
from discord_bot.stockpile.service import StockpileService

# Discord accepts at most this many embeds per message
_EMBEDS_PER_MESSAGE = 10


async def handle_stockpile_show(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    hex: str | None = None,
    city: str | None = None,
) -> None:
    """Handle stockpile show command.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        hex (str | None): Optional hex filter
        city (str | None): Optional city filter
    """
    authorized = await authorize_command(cog=cog, interaction=interaction, roles_key=None)
    if authorized is None or interaction.guild is None:
        return
    config, member = authorized
    guild = interaction.guild

    user_role_ids = [role.id for role in member.roles]
    async with cog.bot.database.session() as session:
        service = StockpileService(session=session)
        stockpiles = list(
            await service.get_accessible_stockpiles(
                guild_id=guild.id,
                user_role_ids=user_role_ids,
                hex_key=hex,
                city=city,
            )
        )

    if not stockpiles:
        await _send_empty_show(
            interaction=interaction, config=config, member=member, hex=hex, city=city
        )
        return

    if config.get(ConfigKey.SHOW_MODE) == ShowMode.COMPACT:
        await _send_compact_show(interaction=interaction, config=config, stockpiles=stockpiles)
        return

    location_embed_config = config.get(ConfigKey.SHOW_LOCATION_EMBED)
    if not location_embed_config:
        await interaction.response.send_message("Show command not configured.", ephemeral=True)
        return

    messages = _build_show_messages(
        guild=guild,
        member=member,
        config=config,
        location_embed_config=location_embed_config,
        stockpiles=stockpiles,
    )
    first_message = True
    for header, embeds in messages:
        if first_message:
            await interaction.response.send_message(
                content=header or "", embeds=embeds, ephemeral=True
            )
            first_message = False
        else:
            await interaction.followup.send(content=header or "", embeds=embeds, ephemeral=True)


async def _send_empty_show(
    *,
    interaction: discord.Interaction,
    config: dict[str, Any],
    member: discord.Member,
    hex: str | None,
    city: str | None,
) -> None:
    """Answer the show command when no stockpile matches.

    Args:
        interaction (discord.Interaction): Discord interaction
        config (dict[str, Any]): Cog configuration
        member (discord.Member): Member running the command
        hex (str | None): Hex filter used
        city (str | None): City filter used
    """
    hex_display = get_hex_display_name(hex) if hex else "all hexes"
    city_display = city or "all cities"

    empty_embed_config = config.get(ConfigKey.SHOW_EMPTY_EMBED)
    if empty_embed_config:
        context = PlaceholderContext(
            guild=interaction.guild,
            member=member,
            extra_data={"hex": hex_display, "city": city_display},
        )
        embed = build_embed(config=EmbedConfig(**empty_embed_config), context=context)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    await interaction.response.send_message(
        f"No stockpiles found at **{hex_display}** - **{city_display}**",
        ephemeral=True,
    )


def _build_show_messages(
    *,
    guild: discord.Guild,
    member: discord.Member,
    config: dict[str, Any],
    location_embed_config: dict[str, Any],
    stockpiles: list[Stockpile],
) -> list[tuple[str | None, list[discord.Embed]]]:
    """Group the stockpiles by location into (header, embeds) messages.

    Each location gets an optional header and one embed per stockpile,
    split into batches Discord accepts; the header only goes with the
    first batch of its location.

    Args:
        guild (discord.Guild): Discord guild
        member (discord.Member): Member running the command
        config (dict[str, Any]): Cog configuration
        location_embed_config (dict[str, Any]): Embed template per stockpile
        stockpiles (list[Stockpile]): Stockpiles the member may view

    Returns:
        list[tuple[str | None, list[discord.Embed]]]: Messages to send in order
    """
    header_template = config.get(ConfigKey.SHOW_HEADER_TEXT)
    embed_config = EmbedConfig(**location_embed_config)
    messages: list[tuple[str | None, list[discord.Embed]]] = []

    for (hex_key, city_name), location_stockpiles in group_stockpiles_by_location(
        stockpiles
    ).items():
        hex_display = get_hex_display_name(hex_key)
        header = (
            format_message(
                header_template,
                hex=hex_display,
                city=city_name,
                count=len(location_stockpiles),
            )
            if header_template
            else None
        )

        location_embeds = [
            build_embed(
                config=embed_config,
                context=PlaceholderContext(
                    guild=guild,
                    member=member,
                    extra_data=build_stockpile_placeholder_data(
                        stockpile=stockpile, hex_display_name=hex_display, guild=guild
                    ),
                ),
            )
            for stockpile in location_stockpiles
        ]

        for i in range(0, len(location_embeds), _EMBEDS_PER_MESSAGE):
            batch = location_embeds[i : i + _EMBEDS_PER_MESSAGE]
            messages.append((header if i == 0 else None, batch))

    return messages


async def _send_compact_show(
    *,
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
        stockpiles=stockpiles,
        header_template=config.get(ConfigKey.SHOW_COMPACT_HEADER_TEXT),
        item_template=item_template,
        guild=interaction.guild,
        hex_display_name_func=get_hex_display_name,
    )
    if embed is None:
        return
    await interaction.response.send_message(embed=embed, ephemeral=True)
