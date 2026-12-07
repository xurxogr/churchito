"""Notification embeds posted to the command channel after a stockpile changes.

Each notification is an embed built from the template configured in the
dashboard; nothing is sent when the channel or the template is missing.
"""

import logging
from datetime import datetime
from typing import Any

import discord

from discord_bot.common.schemas.embed_section import EmbedConfig
from discord_bot.common.services.embed_builder import PlaceholderContext, build_embed
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.formatters import build_stockpile_embed_context

logger = logging.getLogger(__name__)


async def _send_notification(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    template_key: str,
    member: discord.Member,
    extra_data: dict[str, Any],
    label: str,
) -> None:
    """Build the configured embed and post it to the command channel.

    Args:
        guild (discord.Guild): Discord guild
        config (dict[str, Any]): Cog configuration
        template_key (str): Config key holding the embed template
        member (discord.Member): Member the placeholders refer to
        extra_data (dict[str, Any]): Stockpile placeholders
        label (str): Notification kind for log lines ("add", "delete", "edit")
    """
    channel_id = config.get(ConfigKey.COMMAND_CHANNEL)
    embed_config_data = config.get(template_key)

    if not channel_id or not embed_config_data:
        return

    channel = guild.get_channel(channel_id)
    if not channel or not isinstance(channel, discord.TextChannel):
        return

    context = PlaceholderContext(guild=guild, member=member, extra_data=extra_data)
    embed = build_embed(config=EmbedConfig(**embed_config_data), context=context)

    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Cannot send {label} notification: no permission")
    except Exception as e:
        logger.error(f"[{guild.name}] Error sending {label} notification: {e}")


async def send_add_notification(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    name: str,
    hex_display: str,
    city: str,
    code: str,
    roles: list[discord.Role],
    creator: discord.Member,
    created_at: datetime,
) -> None:
    """Send notification embed when a stockpile is added.

    Args:
        guild (discord.Guild): Discord guild
        config (dict[str, Any]): Cog configuration
        name (str): Stockpile name
        hex_display (str): Hex display name
        city (str): City name
        code (str): Access code
        roles (list[discord.Role]): View roles
        creator (discord.Member): User who created the stockpile
        created_at (datetime): Creation timestamp
    """
    extra_data = build_stockpile_embed_context(
        name=name,
        code=code,
        hex_display=hex_display,
        city=city,
        created_at=created_at,
        roles=roles,
        creator=creator,
        guild=guild,
    )
    await _send_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.ADD_NOTIFICATION_TEXT,
        member=creator,
        extra_data=extra_data,
        label="add",
    )


async def send_delete_notification(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    name: str,
    hex_display: str,
    city: str,
    code: str,
    view_role_ids: list[int],
    created_by: int,
    created_at: datetime,
    deleted_by: discord.Member,
) -> None:
    """Send notification embed when a stockpile is deleted.

    Args:
        guild (discord.Guild): Discord guild
        config (dict[str, Any]): Cog configuration
        name (str): Stockpile name
        hex_display (str): Hex display name
        city (str): City name
        code (str): Access code (captured before deletion)
        view_role_ids (list[int]): Role IDs that could view (captured before deletion)
        created_by (int): User ID who created (captured before deletion)
        created_at (datetime): Creation timestamp (captured before deletion)
        deleted_by (discord.Member): User who deleted the stockpile
    """
    extra_data = build_stockpile_embed_context(
        name=name,
        code=code,
        hex_display=hex_display,
        city=city,
        created_at=created_at,
        role_ids=view_role_ids,
        creator_id=created_by,
        guild=guild,
        deleted_by=deleted_by,
    )
    await _send_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.DELETE_NOTIFICATION_TEXT,
        member=deleted_by,
        extra_data=extra_data,
        label="delete",
    )


async def send_clear_notification(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    count: int,
    cleared_by: discord.Member,
) -> None:
    """Send notification embed when every stockpile of the guild is deleted.

    Args:
        guild (discord.Guild): Discord guild
        config (dict[str, Any]): Cog configuration
        count (int): Number of stockpiles deleted
        cleared_by (discord.Member): User who deleted them
    """
    extra_data = {
        "count": count,
        "cleared_by": cleared_by.display_name,
        "cleared_by_mention": cleared_by.mention,
    }
    await _send_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.CLEAR_NOTIFICATION_TEXT,
        member=cleared_by,
        extra_data=extra_data,
        label="clear",
    )


async def send_edit_notification(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    name: str,
    hex_display: str,
    city: str,
    code: str,
    view_role_ids: list[int],
    created_by: int,
    created_at: datetime,
    edited_by: discord.Member,
) -> None:
    """Send notification embed when a stockpile's code is edited.

    Args:
        guild (discord.Guild): Discord guild
        config (dict[str, Any]): Cog configuration
        name (str): Stockpile name
        hex_display (str): Hex display name
        city (str): City name
        code (str): New access code
        view_role_ids (list[int]): Role IDs that can view
        created_by (int): User ID who originally created the stockpile
        created_at (datetime): Original creation timestamp
        edited_by (discord.Member): User who edited the stockpile
    """
    extra_data = build_stockpile_embed_context(
        name=name,
        code=code,
        hex_display=hex_display,
        city=city,
        created_at=created_at,
        role_ids=view_role_ids,
        creator_id=created_by,
        guild=guild,
    )
    extra_data = {
        **extra_data,
        "edited_by": edited_by.display_name,
        "edited_by_mention": edited_by.mention,
    }
    await _send_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.EDIT_NOTIFICATION_TEXT,
        member=edited_by,
        extra_data=extra_data,
        label="edit",
    )
