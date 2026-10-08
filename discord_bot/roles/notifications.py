"""Audit channel notifications and member DMs.

Every send here is best effort: a missing channel, closed DMs or an
over-limit template must never escape into the reaction event or the
command that triggered the notification.
"""

import logging
from typing import Any

import discord

from discord_bot.roles.cog_protocol import RolesCogHandlers
from discord_bot.roles.enums import ConfigKey
from discord_bot.roles.formatters import (
    build_panel_placeholder_data,
    build_role_change_placeholder_data,
    format_message,
)
from discord_bot.roles.models import ReactionPanel

logger = logging.getLogger(__name__)


async def send_audit_message(*, guild: discord.Guild, channel_id: int, message: str) -> None:
    """Send a message to the audit channel.

    Args:
        guild (discord.Guild): Discord guild.
        channel_id (int): Audit channel ID.
        message (str): Message to send.
    """
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return
    try:
        await channel.send(message)
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Cannot send to audit channel")
    except Exception as e:
        logger.error(f"[{guild.name}] Error sending audit message: {e}")


async def send_configured_audit(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    enabled_key: str,
    template_key: str,
    data: dict[str, Any],
) -> None:
    """Send an audit notification when its toggle, channel and template are configured.

    Args:
        guild (discord.Guild): Discord guild.
        config (dict[str, Any]): Cog configuration.
        enabled_key (str): Config key that enables this notification.
        template_key (str): Config key holding the message template.
        data (dict[str, Any]): Placeholder values for the template.
    """
    if not config.get(enabled_key):
        return
    audit_channel_id = config.get(ConfigKey.AUDIT_CHANNEL)
    if not audit_channel_id:
        return
    template = config.get(template_key)
    if not template:
        return
    message = format_message(template, **data)
    await send_audit_message(guild=guild, channel_id=audit_channel_id, message=message)


async def send_panel_edited_audit(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    panel: ReactionPanel,
    member: discord.Member,
) -> None:
    """Send the panel-edited audit notification if configured.

    Args:
        guild (discord.Guild): Discord guild.
        config (dict[str, Any]): Cog configuration.
        panel (ReactionPanel): Panel that was edited.
        member (discord.Member): Member who edited the panel.
    """
    await send_configured_audit(
        guild=guild,
        config=config,
        enabled_key=ConfigKey.AUDIT_PANEL_EDITED,
        template_key=ConfigKey.AUDIT_PANEL_EDITED_MSG,
        data=build_panel_placeholder_data(panel=panel, guild=guild, user=member),
    )


async def _send_dm(
    *, guild: discord.Guild, member: discord.Member, message: str, notice: str
) -> None:
    """DM a member, tolerating closed DMs and undeliverable messages.

    Args:
        guild (discord.Guild): Discord guild, for the log line.
        member (discord.Member): Member to DM.
        message (str): Formatted message.
        notice (str): Notice name for the log line.
    """
    try:
        await member.send(message)
    except discord.Forbidden:
        pass
    except discord.HTTPException as e:
        # Best effort: an undeliverable or over-limit DM (the template is
        # admin-configured) must not skip what follows the notification
        logger.warning(f"[{guild.name}] Could not DM {notice} notice to {member.display_name}: {e}")


async def _notify_role_change(
    *,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
    role: discord.Role,
    config: dict[str, Any],
    dm_key: str,
    audit_enabled_key: str,
    audit_template_key: str,
    notice: str,
) -> None:
    """Send the DM and audit notifications for a role change.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member whose roles changed.
        role (discord.Role): Role added or removed.
        config (dict[str, Any]): Cog configuration.
        dm_key (str): Config key holding the DM template.
        audit_enabled_key (str): Config key that enables the audit notification.
        audit_template_key (str): Config key holding the audit template.
        notice (str): Notice name for the log line.
    """
    data = build_role_change_placeholder_data(panel=panel, guild=guild, user=member, role=role)

    if panel.dm_on_role_change:
        dm_template = config.get(dm_key)
        if dm_template:
            await _send_dm(
                guild=guild,
                member=member,
                message=format_message(dm_template, **data),
                notice=notice,
            )

    await send_configured_audit(
        guild=guild,
        config=config,
        enabled_key=audit_enabled_key,
        template_key=audit_template_key,
        data=data,
    )


async def on_role_added(
    *,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
    role: discord.Role,
    config: dict[str, Any],
) -> None:
    """Notify a role gained through a panel.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member who gained the role.
        role (discord.Role): Role added.
        config (dict[str, Any]): Cog configuration.
    """
    await _notify_role_change(
        panel=panel,
        guild=guild,
        member=member,
        role=role,
        config=config,
        dm_key=ConfigKey.DM_ROLE_ADDED_MSG,
        audit_enabled_key=ConfigKey.AUDIT_USER_ROLE_ADD,
        audit_template_key=ConfigKey.AUDIT_USER_ROLE_ADD_MSG,
        notice="role-added",
    )


async def on_role_removed(
    *,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
    role: discord.Role,
    config: dict[str, Any],
) -> None:
    """Notify a role lost through a panel.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member who lost the role.
        role (discord.Role): Role removed.
        config (dict[str, Any]): Cog configuration.
    """
    await _notify_role_change(
        panel=panel,
        guild=guild,
        member=member,
        role=role,
        config=config,
        dm_key=ConfigKey.DM_ROLE_REMOVED_MSG,
        audit_enabled_key=ConfigKey.AUDIT_USER_ROLE_REMOVE,
        audit_template_key=ConfigKey.AUDIT_USER_ROLE_REMOVE_MSG,
        notice="role-removed",
    )


async def send_missing_role_dm(
    *,
    cog: RolesCogHandlers,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
) -> None:
    """DM a member who reacted without the panel's required role.

    Args:
        cog (RolesCogHandlers): Roles cog.
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member to DM.
    """
    config = await cog._get_config(guild.id)
    dm_template = config.get(ConfigKey.DM_MISSING_ROLE_MSG)
    if not dm_template:
        return

    data = build_panel_placeholder_data(panel=panel, guild=guild, user=member)
    await _send_dm(
        guild=guild,
        member=member,
        message=format_message(dm_template, **data),
        notice="missing-role",
    )
