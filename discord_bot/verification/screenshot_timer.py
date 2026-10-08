"""Screenshot timeout timers: restore on boot, start, cancel and auto-reject."""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME, SCREENSHOT_FALLBACK_TIMEOUT_MINUTES
from discord_bot.verification.enums import ConfigKey, VerificationStatus, VerificationType
from discord_bot.verification.formatters import format_message, get_verification_type_display
from discord_bot.verification.handlers import update_mod_message_status, update_tracker_message
from discord_bot.verification.models import VerificationRequest
from discord_bot.verification.service import VerificationService

logger = logging.getLogger(__name__)


async def restore_pending_verifications(*, cog: VerificationCogHandlers) -> None:
    """Restore screenshot timers for pending verifications.

    Pending requests are not preloaded into memory: lookups fall back to
    the database on demand (see dm_routing.get_pending_verification), so
    guilds with the screenshot timeout disabled do not accumulate entries
    on every boot.

    Args:
        cog (VerificationCogHandlers): Verification cog.
    """
    async with cog.bot.database.session() as session:
        service = VerificationService(session=session)
        config_service = ConfigService(session=session)
        pending_requests = await service.get_all_pending_screenshots()

        now = datetime.now(UTC)
        timers_restored = 0

        for request in pending_requests:
            config = await config_service.get_all_config(
                guild_id=request.guild_id,
                cog_name=COG_NAME,
            )
            remaining_minutes = _remaining_minutes(request=request, config=config, now=now)

            if remaining_minutes <= 0:
                # Time already passed, reject immediately
                cog._background.spawn(
                    cog._auto_reject_by_timeout(
                        request_id=request.id,
                        guild_id=request.guild_id,
                        user_id=request.user_id,
                    ),
                    name=f"verification-auto-reject-{request.id}",
                )
                continue

            cog.start_screenshot_timer(
                request_id=request.id,
                guild_id=request.guild_id,
                user_id=request.user_id,
                timeout_minutes=int(remaining_minutes),
            )
            timers_restored += 1

        if pending_requests:
            logger.info(
                f"Restored {len(pending_requests)} pending verifications ({timers_restored} timers)"
            )


def _remaining_minutes(
    *, request: VerificationRequest, config: dict[str, Any], now: datetime
) -> float:
    """Compute the minutes left before a pending request times out.

    Args:
        request (VerificationRequest): Pending request.
        config (dict[str, Any]): Cog configuration of its guild.
        now (datetime): Current time (UTC).

    Returns:
        float: Remaining minutes; zero or negative when already expired.
    """
    timeout_minutes = config.get(ConfigKey.SCREENSHOT_TIMEOUT_MINUTES) or 0
    if timeout_minutes <= 0:
        # Without a deadline, abandoned requests would stay pending forever
        timeout_minutes = SCREENSHOT_FALLBACK_TIMEOUT_MINUTES

    created_at = request.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    elapsed_minutes = (now - created_at).total_seconds() / 60
    return timeout_minutes - elapsed_minutes


def start_screenshot_timer(
    *,
    cog: VerificationCogHandlers,
    request_id: int,
    guild_id: int,
    user_id: int,
    timeout_minutes: int,
) -> None:
    """Start the screenshot timeout timer of a request, replacing any existing one.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        request_id (int): Request ID.
        guild_id (int): Guild ID.
        user_id (int): User ID.
        timeout_minutes (int): Minutes before auto-rejection.
    """
    cog.cancel_screenshot_timer(request_id)

    task = asyncio.create_task(
        screenshot_timer_task(
            cog=cog,
            request_id=request_id,
            guild_id=guild_id,
            user_id=user_id,
            timeout_minutes=timeout_minutes,
        )
    )
    cog._screenshot_timers[request_id] = task
    logger.info(f"Screenshot timer started for request {request_id} ({timeout_minutes} min)")


def cancel_screenshot_timer(*, cog: VerificationCogHandlers, request_id: int) -> bool:
    """Cancel the screenshot timeout timer of a request.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        request_id (int): Request ID.

    Returns:
        bool: True if cancelled, False if it did not exist.
    """
    task = cog._screenshot_timers.pop(request_id, None)
    if task and not task.done():
        task.cancel()
        logger.info(f"Screenshot timer cancelled for request {request_id}")
        return True
    return False


async def screenshot_timer_task(
    *,
    cog: VerificationCogHandlers,
    request_id: int,
    guild_id: int,
    user_id: int,
    timeout_minutes: int,
) -> None:
    """Sleep for the timeout and then auto-reject the request.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        request_id (int): Request ID.
        guild_id (int): Guild ID.
        user_id (int): User ID.
        timeout_minutes (int): Timeout minutes.
    """
    guild = cog.bot.get_guild(guild_id)
    guild_name = guild.name if guild else f"Guild {guild_id}"
    try:
        await asyncio.sleep(timeout_minutes * 60)
        await cog._auto_reject_by_timeout(request_id=request_id, guild_id=guild_id, user_id=user_id)
    except asyncio.CancelledError:
        logger.debug(f"[{guild_name}] Screenshot timer cancelled for request {request_id}")
    except Exception as e:
        logger.error(f"[{guild_name}] Error in screenshot timer for request {request_id}: {e}")
    finally:
        # Only drop our own entry: a cancelled timer must not pop
        # the replacement timer that superseded it
        if cog._screenshot_timers.get(request_id) is asyncio.current_task():
            del cog._screenshot_timers[request_id]


async def auto_reject_by_timeout(
    *,
    cog: VerificationCogHandlers,
    request_id: int,
    guild_id: int,
    user_id: int,
) -> None:
    """Automatically reject a request due to screenshot timeout.

    Waits for the gateway first: requests that expired while the bot was
    offline are rejected from ``cog_load``, before the guild cache exists,
    and without the guild the moderation message and the user would never
    be updated.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        request_id (int): Request ID.
        guild_id (int): Guild ID.
        user_id (int): User ID.
    """
    await cog.bot.wait_until_ready()

    # Serialized with the DM intake of the same user: both check the
    # status before committing, so a screenshot arriving as the timer
    # fires would otherwise be accepted and the request rejected at once
    async with cog._user_locks.acquire(user_id):
        await reject_if_awaiting_screenshots(
            cog=cog, request_id=request_id, guild_id=guild_id, user_id=user_id
        )


async def reject_if_awaiting_screenshots(
    *,
    cog: VerificationCogHandlers,
    request_id: int,
    guild_id: int,
    user_id: int,
) -> None:
    """Reject a request by screenshot timeout if it is still waiting for them.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        request_id (int): Request ID.
        guild_id (int): Guild ID.
        user_id (int): User ID.
    """
    guild = cog.bot.get_guild(guild_id)
    guild_name = guild.name if guild else f"Guild {guild_id}"

    async with cog.bot.database.session() as session:
        verification_service = VerificationService(session=session)
        config_service = ConfigService(session=session)

        request = await verification_service.get_request(request_id)
        if not request:
            logger.warning(f"[{guild_name}] Request {request_id} not found for auto-rejection")
            return

        if request.status != VerificationStatus.PENDING_SCREENSHOTS:
            logger.debug(
                f"[{guild_name}] Request {request_id} no longer waiting for screenshots "
                f"(status={request.status})"
            )
            return

        config = await config_service.get_all_config(guild_id=guild_id, cog_name=COG_NAME)
        reason = config.get(ConfigKey.REJECT_SCREENSHOT_TIMEOUT) or "Screenshot timeout"
        await verification_service.reject(
            request_id=request_id,
            reviewer_id=cog.bot.user.id if cog.bot.user else 0,
            reviewer_username="Auto",
            reason=reason,
            guild_name=guild_name,
        )
        # Persist the rejection before touching Discord: the timer is
        # already consumed, so if a message edit or DM below failed, the
        # rollback would leave the request awaiting screenshots forever
        await session.commit()

    # The session is closed from here on: every call below is a Discord
    # round-trip and none of them needs the database
    cog._pending_dm_verifications.pop(user_id, None)
    if not guild:
        return

    await _update_mod_message_rejected(guild=guild, request=request, config=config, reason=reason)
    await _dm_timeout_rejection(
        guild=guild, request=request, config=config, reason=reason, user_id=user_id
    )

    # Update tracker in a fresh short session (it may store the tracker message ID)
    async with cog.bot.database.session() as session:
        await update_tracker_message(
            guild=guild,
            config=config,
            verification_service=VerificationService(session=session),
            config_service=ConfigService(session=session),
        )
        await session.commit()


async def _update_mod_message_rejected(
    *,
    guild: discord.Guild,
    request: VerificationRequest,
    config: dict[str, Any],
    reason: str,
) -> None:
    """Mark the moderation message of a timed-out request as rejected (best effort).

    Args:
        guild (discord.Guild): Guild of the request.
        request (VerificationRequest): Rejected request.
        config (dict[str, Any]): Cog configuration.
        reason (str): Rejection reason.
    """
    previous_status = config.get(ConfigKey.STATUS_AWAITING_SCREENSHOTS) or "⏳ Awaiting screenshots"
    rejected_status = format_message(
        template=config.get(ConfigKey.STATUS_REJECTED),
        moderator="Auto",
        moderator_display_name="Auto",
        reason=reason,
    )
    try:
        await update_mod_message_status(
            guild=guild,
            request=request,
            config=config,
            status=rejected_status,
            color=discord.Color.red(),
            previous_statuses=[previous_status],
        )
    except discord.HTTPException as e:
        # The rejection is already committed and this runs in a background
        # timer, so a failing edit must not skip the user DM and the tracker
        logger.warning(
            f"[{guild.name}] Could not update the mod message for the "
            f"screenshot-timeout rejection: {e}"
        )


async def _dm_timeout_rejection(
    *,
    guild: discord.Guild,
    request: VerificationRequest,
    config: dict[str, Any],
    reason: str,
    user_id: int,
) -> None:
    """DM the timeout rejection to the user if still in the guild (best effort).

    Args:
        guild (discord.Guild): Guild of the request.
        request (VerificationRequest): Rejected request.
        config (dict[str, Any]): Cog configuration.
        reason (str): Rejection reason.
        user_id (int): User ID.
    """
    member = guild.get_member(user_id)
    if not member:
        return

    type_display = get_verification_type_display(
        verification_type=VerificationType(request.verification_type),
        config=config,
    )
    rejection_msg = format_message(
        template=config.get(ConfigKey.REJECTION_MESSAGE),
        username=request.username,
        server_name=guild.name,
        verification_type=type_display,
        reason=reason,
    )
    try:
        await member.send(rejection_msg)
    except discord.HTTPException as e:
        # An undeliverable or over-limit DM must not skip the tracker refresh
        logger.warning(f"[{guild.name}] Could not DM the timeout rejection to {member.name}: {e}")
