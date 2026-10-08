"""Startup maintenance and the periodic panel health check."""

import logging
from datetime import UTC, datetime
from typing import Any

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.handlers import update_mod_message_cancelled, update_tracker_message
from discord_bot.verification.handlers.utils import get_pending_status_texts
from discord_bot.verification.models import VerificationRequest
from discord_bot.verification.service import VerificationService

logger = logging.getLogger(__name__)

DEFAULT_HEALTH_CHECK_INTERVAL_MINUTES = 30


async def cleanup_stale_verifications(*, cog: VerificationCogHandlers) -> None:
    """Cancel verifications from users who left while the bot was offline.

    Args:
        cog (VerificationCogHandlers): Verification cog.
    """
    async with cog.bot.database.session() as session:
        service = VerificationService(session=session)
        pending = await service.get_all_pending()

        if not pending:
            logger.debug("No pending verifications to clean")
            return

        logger.info(f"Checking {len(pending)} pending requests...")
        config_service = ConfigService(session=session)
        cancelled_count = 0
        guilds_with_changes: dict[int, tuple[discord.Guild, dict[str, Any]]] = {}

        for request in pending:
            guild = cog.bot.get_guild(request.guild_id)
            if not guild:
                logger.warning(
                    f"[Guild ID: {request.guild_id}] Guild not found for "
                    f"request {request.id} (user={request.username})"
                )
                continue

            if guild.get_member(request.user_id):
                logger.debug(f"[{guild.name}] User {request.username} still in server")
                continue

            config = await config_service.get_all_config(
                guild_id=request.guild_id,
                cog_name=COG_NAME,
            )
            await _cancel_departed_request(
                cog=cog, service=service, guild=guild, request=request, config=config
            )
            guilds_with_changes[guild.id] = (guild, config)
            cancelled_count += 1

        if cancelled_count > 0:
            await session.commit()

            for guild, config in guilds_with_changes.values():
                try:
                    await update_tracker_message(
                        guild=guild,
                        config=config,
                        verification_service=service,
                        config_service=config_service,
                    )
                except Exception as e:
                    logger.error(f"Error updating tracker in {guild.name}: {e}")
            await session.commit()

        logger.info(f"Cleanup completed: {cancelled_count}/{len(pending)} verifications cancelled")


async def _cancel_departed_request(
    *,
    cog: VerificationCogHandlers,
    service: VerificationService,
    guild: discord.Guild,
    request: VerificationRequest,
    config: dict[str, Any],
) -> None:
    """Cancel the request of a user no longer in the guild and update its mod message.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        service (VerificationService): Service bound to the open session.
        guild (discord.Guild): Guild of the request.
        request (VerificationRequest): Pending request.
        config (dict[str, Any]): Cog configuration.
    """
    await service.cancel(request_id=request.id, guild_name=guild.name)
    cog._pending_dm_verifications.pop(request.user_id, None)

    try:
        await update_mod_message_cancelled(
            guild=guild,
            request=request,
            config=config,
            previous_statuses=get_pending_status_texts(config=config, guild=guild),
        )
    except Exception as e:
        logger.error(f"[{guild.name}] Error updating mod message: {e}")

    logger.info(
        f"[{guild.name}] Verification {request.id} cancelled "
        f"(user {request.username} no longer in server)"
    )


async def initialize_trackers(*, cog: VerificationCogHandlers) -> None:
    """Ensure tracker messages exist for every guild with pending verifications.

    Args:
        cog (VerificationCogHandlers): Verification cog.
    """
    async with cog.bot.database.session() as session:
        service = VerificationService(session=session)
        config_service = ConfigService(session=session)

        pending = await service.get_all_pending()
        if not pending:
            logger.debug("No pending verifications to initialize trackers")
            return

        guild_ids = {request.guild_id for request in pending}
        logger.info(f"Initializing trackers for {len(guild_ids)} guilds...")

        for guild_id in guild_ids:
            guild = cog.bot.get_guild(guild_id)
            if not guild:
                continue
            if not await cog._is_cog_enabled(guild_id):
                continue

            config = await config_service.get_all_config(guild_id=guild_id, cog_name=COG_NAME)
            try:
                await update_tracker_message(
                    guild=guild,
                    config=config,
                    verification_service=service,
                    config_service=config_service,
                )
            except Exception as e:
                logger.error(f"Error initializing tracker in {guild.name}: {e}")

        await session.commit()
        logger.info("Tracker initialization completed")


async def run_health_check(*, cog: VerificationCogHandlers, force_all: bool = False) -> None:
    """Run the panel health check on the guilds that are due.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        force_all (bool): Run for every guild, ignoring the per-guild schedule.
    """
    now = datetime.now(UTC)

    for guild in cog.bot.guilds:
        try:
            if not force_all and not cog._schedule.is_due(guild_id=guild.id, now=now):
                continue

            # Interval 0 means the health check is disabled for this guild
            interval = await cog._get_health_check_interval(guild.id)
            if interval == 0:
                cog._schedule.defer(guild_id=guild.id, now=now)
                continue

            await cog._check_verification_message(guild=guild)
            cog._schedule.mark_run(guild_id=guild.id, now=now, interval_minutes=interval)

        except Exception as e:
            logger.error(f"[{guild.name}] Error in health check: {e}")


async def get_health_check_interval(*, cog: VerificationCogHandlers, guild_id: int) -> int:
    """Get the configured health check interval of a guild.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild_id (int): Guild ID.

    Returns:
        int: Interval in minutes (0 if the cog or the check is disabled).
    """
    async with cog.bot.database.session() as session:
        config_service = ConfigService(session=session)

        if not await config_service.is_cog_enabled(guild_id=guild_id, cog_name=COG_NAME):
            return 0

        interval = await config_service.get_value(
            guild_id=guild_id,
            cog_name=COG_NAME,
            key=ConfigKey.HEALTH_CHECK_INTERVAL,
        )
        return interval if interval is not None else DEFAULT_HEALTH_CHECK_INTERVAL_MINUTES
