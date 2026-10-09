"""Announcements posted to the configured channel when a war starts or ends.

Nothing is sent when the channel or the embed template is missing.
"""

import logging
from typing import Any

import discord

from discord_bot.common.schemas.embed_section import EmbedConfig
from discord_bot.common.services.embed_builder import PlaceholderContext, build_embed
from discord_bot.wars.config import ConfigKey

logger = logging.getLogger(__name__)


async def send_war_notification(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    template_key: str,
    member: discord.Member,
    extra_data: dict[str, Any],
    label: str,
) -> None:
    """Build the configured embed and post it to the notification channel.

    Args:
        guild (discord.Guild): Discord guild.
        config (dict[str, Any]): Cog configuration.
        template_key (str): Config key holding the embed template.
        member (discord.Member): Member who started or ended the war.
        extra_data (dict[str, Any]): War placeholders.
        label (str): Notification kind for log lines ("started", "ended").
    """
    channel_id = config.get(ConfigKey.NOTIFICATION_CHANNEL)
    embed_config_data = config.get(template_key)
    if not channel_id or not embed_config_data:
        return

    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        logger.warning(f"[{guild.name}] War channel {channel_id} is not a text channel")
        return

    context = PlaceholderContext(guild=guild, member=member, extra_data=extra_data)
    embed = build_embed(config=EmbedConfig(**embed_config_data), context=context)

    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Cannot send war {label} notification: no permission")
    except Exception as e:
        logger.error(f"[{guild.name}] Error sending war {label} notification: {e}")
