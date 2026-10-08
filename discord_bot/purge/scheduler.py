"""Time-driven purge state: restore on boot, expirations, executions and retention.

The cog's minute loop calls the ``check_*`` functions; they work on the
cog's in-memory tracking dictionaries, which ``restore_active_purges``
fills from the database after a restart.
"""

import logging
from datetime import UTC, datetime, timedelta

import discord

from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey, PurgeStatus
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.service import PurgeService

logger = logging.getLogger(__name__)


def _as_utc(moment: datetime) -> datetime:
    """Normalize a stored datetime to UTC (SQLite drops the timezone).

    Args:
        moment (datetime): Naive or aware datetime.

    Returns:
        datetime: The same instant, timezone-aware in UTC.
    """
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment


def _guild_label(*, cog: PurgeCogHandlers, guild_id: int) -> tuple[discord.Guild | None, str]:
    """Resolve a guild and the name to use in logs when it is unavailable.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild_id (int): Guild ID.

    Returns:
        tuple[discord.Guild | None, str]: The guild (if the bot is in it) and a log label.
    """
    guild = cog.bot.get_guild(guild_id)
    return guild, guild.name if guild else str(guild_id)


def get_cancel_pending_deadline(
    *, timeout_minutes: int, scheduled_for: datetime | None
) -> datetime | None:
    """Get the deadline for a CANCEL_PENDING purge.

    With a positive timeout the deadline is now + timeout. Without a timeout
    the scheduled execution time is used, so the record cannot stay parked
    in CANCEL_PENDING in the database forever.

    Args:
        timeout_minutes (int): Configured MOD_REACTION_TIMEOUT minutes.
        scheduled_for (datetime | None): Scheduled execution time.

    Returns:
        datetime | None: Deadline in UTC, or None if there is none.
    """
    if timeout_minutes > 0:
        return datetime.now(UTC) + timedelta(minutes=timeout_minutes)
    if scheduled_for is None:
        return None
    return _as_utc(scheduled_for)


def schedule_message_deletion(
    *, cog: PurgeCogHandlers, channel_id: int, message_id: int, retention_minutes: int
) -> None:
    """Schedule a message for deletion after the retention period.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        channel_id (int): Channel ID.
        message_id (int): Message ID.
        retention_minutes (int): Minutes until deletion. 0 = don't delete.
    """
    if retention_minutes > 0:
        delete_at = datetime.now(UTC) + timedelta(minutes=retention_minutes)
        cog._pending_deletions[(channel_id, message_id)] = delete_at
        logger.debug(f"Mod message (ID: {message_id}) scheduled for deletion: {delete_at}")


async def restore_active_purges(*, cog: PurgeCogHandlers) -> None:
    """Restore pending, authorized and cancel-pending purges from the database.

    Fills the cog's tracking dictionaries so active purges keep being
    monitored after a bot restart.

    Args:
        cog (PurgeCogHandlers): Purge cog.
    """
    try:
        async with cog.bot.database.session() as session:
            purge_service = PurgeService(session)

            # Without a stored deadline the scheduled execution time is used,
            # so the row cannot stay PENDING forever
            pending_purges = await purge_service.get_pending_purges()
            for record in pending_purges:
                cog._active_purges[record.guild_id] = (
                    record.id,
                    record.expires_at or record.scheduled_for,
                )
                logger.info(f"Pending purge {record.id} restored for guild {record.guild_id}")

            authorized_purges = await purge_service.get_authorized_purges()
            for record in authorized_purges:
                if record.scheduled_for:
                    cog._authorized_purges[record.guild_id] = (record.id, record.scheduled_for)
                    logger.info(
                        f"Authorized purge {record.id} restored for guild {record.guild_id}"
                    )

            cancel_pending_purges = await purge_service.get_cancel_pending_purges()
            for record in cancel_pending_purges:
                await _restore_cancel_pending(cog=cog, record=record)

            total = len(pending_purges) + len(authorized_purges) + len(cancel_pending_purges)
            if total:
                logger.info(f"PurgeCog: {total} purges restored")
    except Exception as e:
        logger.error(f"Error restoring active purges: {e}")


async def _restore_cancel_pending(*, cog: PurgeCogHandlers, record: PurgeRecord) -> None:
    """Track a restored CANCEL_PENDING purge with a fresh deadline from the config.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        record (PurgeRecord): CANCEL_PENDING purge record.
    """
    config = await cog._get_config(record.guild_id)
    timeout_minutes = config.get(ConfigKey.MOD_REACTION_TIMEOUT, 1)
    cancel_expires_at = get_cancel_pending_deadline(
        timeout_minutes=timeout_minutes, scheduled_for=record.scheduled_for
    )
    if cancel_expires_at:
        cog._cancel_pending_purges[record.guild_id] = (record.id, cancel_expires_at)
        logger.info(f"CANCEL_PENDING purge {record.id} restored for guild {record.guild_id}")


async def check_pending_deletions(*, cog: PurgeCogHandlers) -> None:
    """Delete the messages whose retention time has passed.

    Args:
        cog (PurgeCogHandlers): Purge cog.
    """
    now = datetime.now(UTC)
    to_delete = [key for key, delete_at in cog._pending_deletions.items() if delete_at <= now]

    for channel_id, message_id in to_delete:
        cog._pending_deletions.pop((channel_id, message_id), None)
        channel = cog.bot.get_channel(channel_id)
        if not channel or not isinstance(channel, discord.TextChannel):
            continue

        guild = channel.guild
        try:
            # One request instead of fetch + delete
            await channel.get_partial_message(message_id).delete()
            logger.info(
                f"[{guild.name}] Moderation message deleted due to retention in #{channel.name}"
            )
        except discord.NotFound:
            pass  # Already deleted
        except Exception as e:
            logger.error(
                f"[{guild.name}] Error deleting moderation message (ID: {message_id}): {e}"
            )


async def check_expired_purges(*, cog: PurgeCogHandlers) -> None:
    """Expire the PENDING purges that passed their authorization deadline.

    Args:
        cog (PurgeCogHandlers): Purge cog.
    """
    now = datetime.now(UTC)
    expired_guilds = [
        guild_id
        for guild_id, (_purge_id, expires_at) in cog._active_purges.items()
        if expires_at and _as_utc(expires_at) <= now
    ]

    for guild_id in expired_guilds:
        purge_id, _ = cog._active_purges.pop(guild_id)
        guild, guild_name = _guild_label(cog=cog, guild_id=guild_id)
        logger.info(f"[{guild_name}] Purge {purge_id} has expired")

        try:
            await _close_purge(cog=cog, guild=guild, purge_id=purge_id, status=PurgeStatus.EXPIRED)
        except Exception as e:
            logger.error(f"[{guild_name}] Error expiring purge {purge_id}: {e}")


async def check_cancel_pending_expired(*, cog: PurgeCogHandlers) -> None:
    """Revert the CANCEL_PENDING purges whose vote window closed to AUTHORIZED.

    Args:
        cog (PurgeCogHandlers): Purge cog.
    """
    now = datetime.now(UTC)
    expired_guilds = [
        guild_id
        for guild_id, (_purge_id, expires_at) in cog._cancel_pending_purges.items()
        if expires_at <= now
    ]

    for guild_id in expired_guilds:
        purge_id, _ = cog._cancel_pending_purges.pop(guild_id)
        guild, guild_name = _guild_label(cog=cog, guild_id=guild_id)
        logger.info(
            f"[{guild_name}] Purge {purge_id} cancellation expired, reverting to AUTHORIZED"
        )

        try:
            async with cog.bot.database.session() as session:
                purge_service = PurgeService(session)
                await purge_service.clear_cancellations(purge_id)
                record = await purge_service.update_status(
                    purge_id=purge_id, status=PurgeStatus.AUTHORIZED
                )

                # Track for execution again: after a restart the purge is
                # only in _cancel_pending_purges, so without this re-add it
                # would never execute
                if record and record.scheduled_for:
                    cog._authorized_purges[guild_id] = (purge_id, _as_utc(record.scheduled_for))

                if record and guild:
                    config = await cog._get_config(guild_id)
                    await cog._update_mod_message(guild=guild, record=record, config=config)

                await session.commit()
        except Exception as e:
            logger.error(f"[{guild_name}] Error reverting purge {purge_id} cancellation: {e}")


async def check_ready_purges(*, cog: PurgeCogHandlers) -> None:
    """Execute the AUTHORIZED purges that reached their execution time.

    Args:
        cog (PurgeCogHandlers): Purge cog.
    """
    now = datetime.now(UTC)
    ready_guilds = [
        guild_id
        for guild_id, (_purge_id, scheduled_for) in cog._authorized_purges.items()
        if _as_utc(scheduled_for) <= now
    ]

    for guild_id in ready_guilds:
        purge_id, _ = cog._authorized_purges.pop(guild_id)
        _guild, guild_name = _guild_label(cog=cog, guild_id=guild_id)
        logger.info(f"[{guild_name}] Purge {purge_id} ready to execute")

        try:
            await cog._execute_purge(guild_id=guild_id, purge_id=purge_id)
        except Exception as e:
            logger.error(f"[{guild_name}] Error executing purge {purge_id}: {e}")
            await mark_purge_failed(cog=cog, guild_id=guild_id, purge_id=purge_id)


async def mark_purge_failed(*, cog: PurgeCogHandlers, guild_id: int, purge_id: int) -> None:
    """Mark a purge as FAILED after an execution error.

    Leaving it AUTHORIZED would create a zombie row that nothing tracks in
    memory and that is reloaded on every boot.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild_id (int): Guild ID.
        purge_id (int): Purge ID.
    """
    guild, guild_name = _guild_label(cog=cog, guild_id=guild_id)
    try:
        await _close_purge(cog=cog, guild=guild, purge_id=purge_id, status=PurgeStatus.FAILED)
    except Exception as e:
        logger.error(f"[{guild_name}] Error marking purge {purge_id} as failed: {e}")


async def _close_purge(
    *,
    cog: PurgeCogHandlers,
    guild: discord.Guild | None,
    purge_id: int,
    status: PurgeStatus,
) -> None:
    """Store a final status and update the moderation message accordingly.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild (discord.Guild | None): Guild, or None when the bot is no longer in it.
        purge_id (int): Purge ID.
        status (PurgeStatus): Final status (EXPIRED or FAILED).
    """
    async with cog.bot.database.session() as session:
        record = await PurgeService(session).update_status(purge_id=purge_id, status=status)

        if record and guild:
            config = await cog._get_config(guild.id)
            await cog._update_mod_message(
                guild=guild, record=record, config=config, remove_view=True
            )
            cog._maybe_schedule_mod_message_deletion(record=record, config=config)

        await session.commit()
