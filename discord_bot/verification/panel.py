"""Panel logic and health check for the verification cog."""

from __future__ import annotations

import logging
from typing import Any

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import delete_message
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.formatters import create_panel_embed, format_message
from discord_bot.verification.views import VerificationPanelView

logger = logging.getLogger(__name__)


def get_mod_channel(
    guild: discord.Guild,
    config: dict[str, Any],
    bot_user: discord.User | discord.ClientUser | None,
) -> discord.TextChannel | None:
    """Get moderation channel if configured and accessible.

    Args:
        guild (discord.Guild): Guild.
        config (dict[str, Any]): Cog configuration.
        bot_user (discord.User | discord.ClientUser | None): Bot user.

    Returns:
        discord.TextChannel | None: Moderation channel or None if not available.
    """
    mod_channel_id = config.get(ConfigKey.MOD_NOTIFICATION_CHANNEL)
    if not mod_channel_id:
        return None

    mod_channel = guild.get_channel(mod_channel_id)
    if not mod_channel or not isinstance(mod_channel, discord.TextChannel):
        return None

    # Verify bot permissions
    if bot_user is None:
        return None

    bot_member = guild.get_member(bot_user.id)
    if not bot_member:
        return None

    permissions = mod_channel.permissions_for(bot_member)
    if not permissions.send_messages:
        return None

    return mod_channel


async def check_verification_message(
    cog: VerificationCogHandlers,
    guild: discord.Guild,
    recreate: bool = False,
) -> None:
    """Verify and restore verification panel for a guild.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        guild (discord.Guild): Guild to verify.
        recreate (bool): If True, deletes existing panel and recreates it
            (used when panel configuration changes).
    """
    # Served from the per-guild cache: this runs on every health check tick and
    # the Discord calls below must not hold a database connection
    snapshot = await cog._config_cache.get(guild.id)
    if not snapshot.enabled:
        return
    config = snapshot.config

    # Get configured channel
    channel_id = config.get(ConfigKey.VERIFICATION_CHANNEL)
    if not channel_id:
        return  # No channel configured

    channel = guild.get_channel(channel_id)
    if not channel or not isinstance(channel, discord.TextChannel):
        logger.warning(f"[{guild.name}] Verification channel (ID: {channel_id}) not found")
        return

    # Get current panel
    panel_message_id = config.get(ConfigKey.PANEL_MESSAGE_ID)
    panel_channel_id = config.get(ConfigKey.PANEL_CHANNEL_ID)

    # If recreate=True, delete old panel and create new
    if recreate:
        if panel_message_id and panel_channel_id:
            await delete_message(
                guild=guild,
                channel_id=panel_channel_id,
                message_id=panel_message_id,
            )
        await cog._create_verification_message(
            guild=guild,
            channel=channel,
            config=config,
        )
        return

    # Case 1: No panel, create a new one
    if not panel_message_id:
        logger.info(f"[{guild.name}] Creating verification panel in #{channel.name}")
        await cog._create_verification_message(
            guild=guild,
            channel=channel,
            config=config,
        )
        return

    # Case 2: Channel changed, delete old panel and create new
    if panel_channel_id and panel_channel_id != channel_id:
        old_channel = guild.get_channel(panel_channel_id)
        old_channel_name = f"#{old_channel.name}" if old_channel else f"ID:{panel_channel_id}"
        logger.info(f"[{guild.name}] Moving panel from {old_channel_name} to #{channel.name}")
        await delete_message(
            guild=guild,
            channel_id=panel_channel_id,
            message_id=panel_message_id,
        )
        await cog._create_verification_message(
            guild=guild,
            channel=channel,
            config=config,
        )
        return

    # Case 3: Verify that the panel exists and has buttons (if applicable)
    try:
        message = await channel.fetch_message(panel_message_id)

        # Check if verification is enabled and mod channel accessible
        verification_enabled = config.get(ConfigKey.VERIFICATION_ENABLED)
        mod_channel = get_mod_channel(guild=guild, config=config, bot_user=cog.bot.user)
        is_configured = verification_enabled is not False and mod_channel is not None

        # Only check for buttons if verification is enabled (buttons expected)
        if is_configured and not message.components:
            logger.info(f"[{guild.name}] Panel without buttons, restoring...")
            await delete_message(
                guild=guild,
                channel_id=channel.id,
                message_id=panel_message_id,
            )
            await cog._create_verification_message(
                guild=guild,
                channel=channel,
                config=config,
            )
        # If verification is disabled but panel has buttons, update it
        elif not is_configured and message.components:
            logger.info(f"[{guild.name}] Verification disabled but panel has buttons, updating...")
            await delete_message(
                guild=guild,
                channel_id=channel.id,
                message_id=panel_message_id,
            )
            await cog._create_verification_message(
                guild=guild,
                channel=channel,
                config=config,
            )
    except discord.NotFound:
        logger.info(f"[{guild.name}] Panel not found, restoring...")
        await cog._create_verification_message(
            guild=guild,
            channel=channel,
            config=config,
        )
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] No permission to verify panel")


async def _store_panel_location(
    cog: VerificationCogHandlers,
    guild: discord.Guild,
    message_id: int,
    channel_id: int,
) -> None:
    """Persist where the panel lives, in a short session opened after the send.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        guild (discord.Guild): Panel guild.
        message_id (int): ID of the posted panel message.
        channel_id (int): Channel holding the panel.
    """
    async with cog.bot.database.session() as session:
        config_service = ConfigService(session=session)
        await config_service.set_value(
            guild_id=guild.id,
            cog_name=COG_NAME,
            key=ConfigKey.PANEL_MESSAGE_ID,
            value=message_id,
        )
        await config_service.set_value(
            guild_id=guild.id,
            cog_name=COG_NAME,
            key=ConfigKey.PANEL_CHANNEL_ID,
            value=channel_id,
        )
        await session.commit()
    cog._config_cache.invalidate(guild.id)


async def create_verification_message(
    cog: VerificationCogHandlers,
    guild: discord.Guild,
    channel: discord.TextChannel,
    config: dict[str, Any],
) -> None:
    """Create verification panel in a channel and remember where it was posted.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        guild (discord.Guild): Panel guild.
        channel (discord.TextChannel): Channel where to create.
        config (dict[str, Any]): Cog configuration.
    """
    # Check if verification is enabled
    verification_enabled = config.get(ConfigKey.VERIFICATION_ENABLED)
    if verification_enabled is False:
        logger.info(f"[{guild.name}] Verification manually disabled")

    # Verify that moderation channel is configured and accessible
    mod_channel = get_mod_channel(guild=guild, config=config, bot_user=cog.bot.user)
    if not mod_channel:
        logger.warning(
            f"[{guild.name}] Verification disabled: "
            f"moderation channel not configured or no permissions"
        )

    is_configured = verification_enabled is not False and mod_channel is not None

    if is_configured:
        # Verification enabled - show buttons
        formatted_message = format_message(
            template=config.get(ConfigKey.VERIFICATION_PANEL_MESSAGE),
            server_name=guild.name,
        )
        view: discord.ui.View | None = VerificationPanelView(
            verify_label=config.get(ConfigKey.VERIFY_BUTTON_TEXT) or "Verify",
            ally_label=config.get(ConfigKey.VERIFY_ALLY_BUTTON_TEXT) or "Verify as Ally",
        )
    else:
        # Verification disabled - show message without buttons
        formatted_message = format_message(
            template=config.get(ConfigKey.VERIFICATION_DISABLED_MESSAGE),
            server_name=guild.name,
        )
        view = None

    # Create embed for the message
    embed = create_panel_embed(formatted_message)

    try:
        if view:
            new_message = await channel.send(embed=embed, view=view)
        else:
            new_message = await channel.send(embed=embed)
        await _store_panel_location(
            cog=cog, guild=guild, message_id=new_message.id, channel_id=channel.id
        )
        logger.info(f"[{guild.name}] Verification panel created in #{channel.name}")
    except discord.Forbidden:
        logger.error(f"[{guild.name}] No permission to send panel in #{channel.name}")
