"""Pinned message listing every stockpile of a guild.

The board is a plain message at the bottom of the command channel; every
change reposts it and deletes the previous one, and its location is stored
in the cog configuration so it survives restarts.
"""

import logging

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import delete_message, get_hex_display_name
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.config import COG_NAME
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.formatters import format_stockpile_list
from discord_bot.stockpile.service import StockpileService

logger = logging.getLogger(__name__)


async def update_pinned_message(*, cog: StockpileCogHandlers, guild: discord.Guild) -> None:
    """Update the pinned message showing all stockpiles.

    Posts a fresh message at the bottom of the channel and then deletes
    the previous one (if any), so a failed send never erases the board.
    Serialized per guild: two overlapping commands would otherwise delete
    the same stored ID and leave an extra message orphaned in the channel.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild (discord.Guild): Guild to update pinned message for
    """
    async with cog._pinned_locks.acquire(guild.id):
        await _replace_pinned_message(cog=cog, guild=guild)


async def _replace_pinned_message(*, cog: StockpileCogHandlers, guild: discord.Guild) -> None:
    """Post a fresh pinned message and delete the stored one.

    The database is only touched in two short sessions, before and after
    the Discord calls, so a slow send never holds a connection.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild (discord.Guild): Guild to update pinned message for
    """
    async with cog.bot.database.session() as session:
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
        stockpiles=stockpiles,
        header_template=header_template,
        item_template=item_template,
        guild=guild,
        hex_display_name_func=get_hex_display_name,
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
        await delete_message(guild=guild, channel_id=old_channel_id, message_id=old_message_id)

    await _store_pinned_location(
        cog=cog, guild=guild, message_id=new_message.id, channel_id=channel.id
    )
    logger.info(f"[{guild.name}] Pinned message updated in #{channel.name}")


async def delete_pinned_message(*, cog: StockpileCogHandlers, guild: discord.Guild) -> None:
    """Delete the pinned message for a guild.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild (discord.Guild): Guild to delete pinned message for
    """
    async with cog._pinned_locks.acquire(guild.id):
        async with cog.bot.database.session() as session:
            config_service = ConfigService(session=session)
            config = await config_service.get_all_config(guild_id=guild.id, cog_name=COG_NAME)

        old_message_id = config.get(ConfigKey.PINNED_MESSAGE_ID)
        old_channel_id = config.get(ConfigKey.PINNED_CHANNEL_ID)

        if not old_message_id or not old_channel_id:
            return

        await delete_message(guild=guild, channel_id=old_channel_id, message_id=old_message_id)

        await _store_pinned_location(cog=cog, guild=guild, message_id=None, channel_id=None)
        logger.info(f"[{guild.name}] Pinned message deleted")


async def _store_pinned_location(
    *,
    cog: StockpileCogHandlers,
    guild: discord.Guild,
    message_id: int | None,
    channel_id: int | None,
) -> None:
    """Persist (or clear) where the pinned message lives.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild (discord.Guild): Guild the pinned message belongs to
        message_id (int | None): New message ID, or None to clear it
        channel_id (int | None): New channel ID, or None to clear it
    """
    async with cog.bot.database.session() as session:
        config_service = ConfigService(session=session)
        await config_service.set_values(
            guild_id=guild.id,
            cog_name=COG_NAME,
            values={
                ConfigKey.PINNED_MESSAGE_ID: message_id,
                ConfigKey.PINNED_CHANNEL_ID: channel_id,
            },
        )
        await session.commit()
    cog._config_cache.invalidate(guild.id)
