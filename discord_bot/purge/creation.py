"""Handler of the purge commands: creation of a purge and its moderation message."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import discord

from discord_bot.common.utils import has_any_role
from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey, PurgeStatus, PurgeType
from discord_bot.purge.formatters import format_message, get_mod_message_content
from discord_bot.purge.guild_config import (
    build_config_snapshot,
    get_admin_roles_for_purge,
    get_purge_display_name,
    get_required_reactions,
)
from discord_bot.purge.messaging import create_mod_view
from discord_bot.purge.service import PurgeService

logger = logging.getLogger(__name__)


async def handle_purge(
    *,
    cog: PurgeCogHandlers,
    interaction: discord.Interaction,
    hours: int,
    purge_type: PurgeType,
) -> None:
    """Handle a purge command (unified for all types).

    Args:
        cog (PurgeCogHandlers): Purge cog.
        interaction (discord.Interaction): Discord interaction.
        hours (int): Number of hours until execution.
        purge_type (PurgeType): Type of purge to start.
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    guild = interaction.guild
    user = interaction.user

    await interaction.response.defer(ephemeral=True)

    config = await cog._get_config(guild.id)

    admin_roles = get_admin_roles_for_purge(config=config, purge_type=purge_type)
    if not has_any_role(member=user, role_ids=admin_roles):
        await interaction.followup.send(
            config.get(ConfigKey.MOD_NO_PERMISSION_TEXT, "No permissions."),
            ephemeral=True,
        )
        return

    # Serialize check-and-create per guild: SELECT ... FOR UPDATE cannot lock
    # rows that do not exist yet (and SQLite ignores it), so two overlapping
    # commands would both pass the active-purge check and create two purges
    async with cog._creation_locks.acquire(guild.id):
        await create_purge(
            cog=cog,
            interaction=interaction,
            guild=guild,
            user=user,
            config=config,
            hours=hours,
            purge_type=purge_type,
        )


def _resolve_mod_channel(
    *, guild: discord.Guild, config: dict[str, Any]
) -> discord.TextChannel | str:
    """Find the configured moderation channel.

    Args:
        guild (discord.Guild): Discord guild.
        config (dict[str, Any]): Cog configuration.

    Returns:
        discord.TextChannel | str: The channel, or the error text to answer with.
    """
    mod_channel_id = config.get(ConfigKey.MOD_CHANNEL)
    if not mod_channel_id:
        return "Error: Moderation channel not configured."
    mod_channel = guild.get_channel(mod_channel_id)
    if not mod_channel or not isinstance(mod_channel, discord.TextChannel):
        return "Error: Moderation channel not found."
    return mod_channel


def _schedule_times(
    *, now: datetime, hours: int, config: dict[str, Any]
) -> tuple[datetime, datetime | None]:
    """Compute the execution time and the authorization deadline of a new purge.

    Args:
        now (datetime): Creation time (UTC).
        hours (int): Number of hours until execution.
        config (dict[str, Any]): Cog configuration.

    Returns:
        tuple[datetime, datetime | None]: Execution time rounded up to the
            next full hour, and the authorization deadline (None without timeout).
    """
    scheduled_for = now + timedelta(hours=hours)
    if scheduled_for.minute > 0 or scheduled_for.second > 0:
        scheduled_for = (scheduled_for + timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0
        )
    else:
        scheduled_for = scheduled_for.replace(second=0, microsecond=0)

    timeout_minutes = config.get(ConfigKey.MOD_REACTION_TIMEOUT, 1)
    expires_at = now + timedelta(minutes=timeout_minutes) if timeout_minutes > 0 else None
    return scheduled_for, expires_at


async def _log_creation(
    *,
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    user: discord.Member,
    config: dict[str, Any],
    public_id: str,
    purge_type: PurgeType,
    hours: int,
    scheduled_for: datetime,
) -> None:
    """Send the creation entry to the log channel.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild (discord.Guild): Discord guild.
        user (discord.Member): Member who ran the command.
        config (dict[str, Any]): Cog configuration.
        public_id (str): Public ID of the new purge.
        purge_type (PurgeType): Purge type.
        hours (int): Number of hours until execution.
        scheduled_for (datetime): Execution time.
    """
    log_template = config.get(
        ConfigKey.LOG_CREATED,
        "Purge **{purge_type}** created by **{user}** - Execution: {scheduled_for} ({hours}h)",
    )
    log_message = format_message(
        template=log_template,
        user=user.display_name,
        purge_type=get_purge_display_name(config=config, purge_type=purge_type),
        hours=str(hours),
        scheduled_for=scheduled_for.strftime("%Y-%m-%d %H:%M UTC"),
    )
    await cog._send_log(guild=guild, config=config, public_id=public_id, message=log_message)


async def create_purge(
    *,
    cog: PurgeCogHandlers,
    interaction: discord.Interaction,
    guild: discord.Guild,
    user: discord.Member,
    config: dict[str, Any],
    hours: int,
    purge_type: PurgeType,
) -> None:
    """Create the purge record and post the moderation message.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        interaction (discord.Interaction): Deferred command interaction.
        guild (discord.Guild): Guild where the purge is created.
        user (discord.Member): Member who ran the command.
        config (dict[str, Any]): Cog configuration for the guild.
        hours (int): Number of hours until execution.
        purge_type (PurgeType): Type of purge to start.
    """
    async with cog.bot.database.session() as session:
        purge_service = PurgeService(session)

        # Creation is serialized per guild, see handle_purge
        if await purge_service.get_active_purge_for_update(guild.id):
            await interaction.followup.send(
                config.get(ConfigKey.MOD_ACTIVE_PURGE_TEXT, "There's already an active purge."),
                ephemeral=True,
            )
            return

        # Resolve the moderation channel BEFORE creating the record: the
        # session auto-commits on a clean exit, so returning after the
        # creation would persist a purge that nothing tracks in memory,
        # blocking every new purge until the next restart
        mod_channel = _resolve_mod_channel(guild=guild, config=config)
        if isinstance(mod_channel, str):
            await interaction.followup.send(mod_channel, ephemeral=True)
            return

        scheduled_for, expires_at = _schedule_times(
            now=datetime.now(UTC), hours=hours, config=config
        )
        record = await purge_service.create_purge(
            guild_id=guild.id,
            purge_type=purge_type,
            initiated_by=user.id,
            config_snapshot=build_config_snapshot(cog=cog, config=config, purge_type=purge_type),
            scheduled_for=scheduled_for,
            expires_at=expires_at,
        )
        logger.info(f"[{guild.name}] Purge {record.id} created by {user.display_name}")
        await _log_creation(
            cog=cog,
            guild=guild,
            user=user,
            config=config,
            public_id=record.public_id,
            purge_type=purge_type,
            hours=hours,
            scheduled_for=scheduled_for,
        )

        # The initiator counts as an authorization, so a single required
        # reaction authorizes the purge right away
        required = get_required_reactions(cog=cog, config=config)
        if len(record.authorized_by) >= required:
            updated_record = await cog._authorize_purge(
                guild=guild,
                record=record,
                config=config,
                purge_service=purge_service,
                session=session,
            )
            if updated_record:
                record = updated_record

        content = get_mod_message_content(guild=guild, record=record, config=config)
        view = create_mod_view(record=record, config=config)
        try:
            mod_message = await mod_channel.send(content=content, view=view)
        except discord.HTTPException as e:
            # Without a moderation message nobody can authorize or cancel the
            # purge, so cancel the creation: roll back the record (the session
            # would auto-commit it on a clean exit) and drop the execution
            # entry a self-authorization just registered
            logger.error(f"[{guild.name}] Could not post the purge moderation message: {e}")
            await session.rollback()
            cog._authorized_purges.pop(guild.id, None)
            await interaction.followup.send(
                "Error: Could not send the message to the moderation channel.",
                ephemeral=True,
            )
            return

        await purge_service.update_mod_message(
            purge_id=record.id,
            channel_id=mod_channel.id,
            message_id=mod_message.id,
        )

        if record.status == PurgeStatus.AUTHORIZED:
            await cog._send_user_message(guild=guild, record=record, config=config, session=session)
        else:
            # Register in memory for expiration control; without a timeout,
            # the scheduled execution time is the deadline so the purge
            # cannot stay PENDING forever
            cog._active_purges[guild.id] = (record.id, expires_at or scheduled_for)

        await session.commit()

        await interaction.followup.send(
            f"Purge started. Message sent to {mod_channel.mention}.",
            ephemeral=True,
        )
