"""Moderation and user messages of a purge.

The moderation message carries the authorize/stop buttons and is rebuilt
from the record after every vote and during the execution; the user message
announces the purge with the confirmation button.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import discord
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.utils import utc_timestamp
from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey, PurgeStatus, PurgeType
from discord_bot.purge.formatters import (
    format_message,
    format_roles,
    get_button_style,
    get_mod_message_content,
)
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.service import PurgeService
from discord_bot.purge.views import ModAuthorizationView, UserConfirmationView

logger = logging.getLogger(__name__)

# In test mode an authorized purge executes this soon instead of at the scheduled time
TEST_MODE_EXECUTION_DELAY = timedelta(minutes=2)

# Statuses whose moderation message keeps its buttons
_VOTABLE_STATUSES = frozenset(
    {PurgeStatus.PENDING, PurgeStatus.AUTHORIZED, PurgeStatus.CANCEL_PENDING}
)
# Statuses whose moderation message drops its buttons
_FINAL_STATUSES = frozenset(
    {PurgeStatus.CANCELLED, PurgeStatus.EXPIRED, PurgeStatus.EXECUTED, PurgeStatus.FAILED}
)


def create_mod_view(*, record: PurgeRecord, config: dict[str, Any]) -> ModAuthorizationView:
    """Create the moderation view with the buttons matching the record status.

    Args:
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.

    Returns:
        ModAuthorizationView: View with the appropriate buttons.
    """
    button_color = config.get(ConfigKey.MOD_BUTTON_COLOR, "green")
    authorize_label = config.get(ConfigKey.MOD_BUTTON_TEXT, "🔑 Authorize purge")
    cancel_label = config.get(ConfigKey.MOD_STOP_BUTTON_TEXT, "🛑 Stop purge")

    return ModAuthorizationView(
        public_id=record.public_id,
        status=PurgeStatus(record.status),
        authorize_label=authorize_label,
        cancel_label=cancel_label,
        button_style=get_button_style(button_color),
    )


async def authorize_purge(
    *,
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    purge_service: PurgeService,
    session: AsyncSession,
) -> PurgeRecord | None:
    """Transition a purge to AUTHORIZED, track it for execution and announce it.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        purge_service (PurgeService): Purge service bound to ``session``.
        session (AsyncSession): Database session.

    Returns:
        PurgeRecord | None: Updated record, or None if the update failed.
    """
    exec_scheduled_for: datetime | None
    if cog._is_test_mode_enabled(config):
        exec_scheduled_for = datetime.now(UTC) + TEST_MODE_EXECUTION_DELAY
    else:
        exec_scheduled_for = record.scheduled_for

    updated_record = await purge_service.update_status(
        purge_id=record.id,
        status=PurgeStatus.AUTHORIZED,
        scheduled_for=exec_scheduled_for,
    )
    if not updated_record:
        return None

    logger.info(
        f"[{guild.name}] Purge {record.id} authorized, execution scheduled for {exec_scheduled_for}"
    )

    # Move from expiration tracking to execution tracking
    cog._active_purges.pop(guild.id, None)
    if exec_scheduled_for:
        cog._authorized_purges[guild.id] = (updated_record.id, exec_scheduled_for)

    await cog._send_user_message(guild=guild, record=updated_record, config=config, session=session)

    return updated_record


async def update_mod_message(
    *,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    remove_view: bool = False,
    execution_logs: Sequence[str] | None = None,
) -> None:
    """Rebuild the moderation message from the record.

    Args:
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        remove_view (bool): If True, removes the buttons.
        execution_logs (Sequence[str] | None): Execution logs to append.
    """
    if not record.mod_message_id or not record.mod_channel_id:
        return

    channel = guild.get_channel(record.mod_channel_id)
    if not channel or not isinstance(channel, discord.TextChannel):
        return

    # The content is rebuilt from the record, so a partial message edits in
    # one request instead of fetch + edit (this runs after every role while
    # a purge executes)
    message = channel.get_partial_message(record.mod_message_id)
    content = get_mod_message_content(
        guild=guild, record=record, config=config, execution_logs=execution_logs
    )

    try:
        if remove_view or record.status in _FINAL_STATUSES:
            await message.edit(content=content, view=None)
        elif record.status in _VOTABLE_STATUSES:
            await message.edit(content=content, view=create_mod_view(record=record, config=config))
        else:
            await message.edit(content=content)
    except discord.HTTPException as e:
        logger.warning(f"[{guild.name}] Could not update purge moderation message: {e}")


def _user_message_content(
    *, guild: discord.Guild, record: PurgeRecord, config: dict[str, Any]
) -> str:
    """Fill the user announcement template for a purge.

    Args:
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.

    Returns:
        str: Message content.
    """
    if PurgeType(record.purge_type) == PurgeType.GLOBAL:
        template = config.get(ConfigKey.GLOBAL_MESSAGE_TEMPLATE)
        role_ids = config.get(ConfigKey.GLOBAL_EXCLUDED_ROLES, [])
    else:
        template = config.get(ConfigKey.WAR_MESSAGE_TEMPLATE)
        role_ids = config.get(ConfigKey.WAR_AFFECTED_ROLES, [])
    roles_text = format_roles(guild=guild, role_ids=role_ids)

    reaction_role_id = config.get(ConfigKey.USER_REACTION_ROLE)
    reaction_role = guild.get_role(reaction_role_id) if reaction_role_id else None
    reaction_role_text = reaction_role.mention if reaction_role else ""

    # Discord dynamic timestamps: full date + relative
    day = "Not scheduled"
    discord_timestamp = ""
    discord_timestamp_relative = ""
    if record.scheduled_for:
        unix_ts = utc_timestamp(record.scheduled_for)
        day = record.scheduled_for.strftime("%Y-%m-%d %H:%M UTC")
        discord_timestamp = f"<t:{unix_ts}:f>"
        discord_timestamp_relative = f"<t:{unix_ts}:R>"
    date = f"{discord_timestamp} ({discord_timestamp_relative})"

    return format_message(
        template=template,
        roles=roles_text,
        date=date,
        relative_date=discord_timestamp_relative,
        day=day,
        reaction_role=reaction_role_text,
        # Maintain compatibility with old placeholders
        fecha=date,
        fecha_relativa=discord_timestamp_relative,
        dia=day,
        reaction_rol=reaction_role_text,
    )


async def send_user_message(
    *,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    session: AsyncSession,
) -> None:
    """Post the announcement with the confirmation button to the user channel.

    Args:
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        session (AsyncSession): Database session the message IDs are stored with.
    """
    user_channel_id = config.get(ConfigKey.USER_CHANNEL)
    if not user_channel_id:
        return

    channel = guild.get_channel(user_channel_id)
    if not channel or not isinstance(channel, discord.TextChannel):
        return

    content = _user_message_content(guild=guild, record=record, config=config)
    view = UserConfirmationView(
        public_id=record.public_id,
        confirm_label=config.get(ConfigKey.USER_BUTTON_TEXT, "🛡️ Confirm stay"),
        button_style=get_button_style(config.get(ConfigKey.USER_BUTTON_COLOR, "green")),
    )

    try:
        # The admin-authored template pings the affected/reaction roles on
        # purpose, so opt back into the pings the bot default suppresses
        user_message = await channel.send(
            content=content,
            view=view,
            allowed_mentions=discord.AllowedMentions(everyone=True, roles=True),
        )
    except discord.HTTPException as e:
        # The decision is already recorded; losing the announcement must not
        # roll back the committed purge state
        logger.warning(f"[{guild.name}] Could not send purge user message: {e}")
        return

    await PurgeService(session).update_user_message(
        purge_id=record.id,
        channel_id=channel.id,
        message_id=user_message.id,
    )
