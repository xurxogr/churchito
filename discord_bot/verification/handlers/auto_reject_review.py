"""Manual review of an auto-rejected verification."""

import logging
from typing import Any

import discord
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.services.config_service import ConfigService
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.enums import ConfigKey, VerificationStatus
from discord_bot.verification.handlers.mod_action import authorize_and_defer
from discord_bot.verification.handlers.mod_messages import (
    update_mod_message_for_manual_review,
    update_tracker_message,
)
from discord_bot.verification.models import VerificationRequest
from discord_bot.verification.service import VerificationService

logger = logging.getLogger(__name__)


def is_auto_rejected(request: VerificationRequest) -> bool:
    """Whether the request was rejected automatically (by the "Auto" reviewer).

    Args:
        request (VerificationRequest): Request to check.

    Returns:
        bool: True if auto-rejected.
    """
    return request.status == VerificationStatus.REJECTED and request.reviewed_by_username == "Auto"


async def review_refusal(
    service: VerificationService,
    config: dict[str, Any],
    guild_id: int,
    request: VerificationRequest | None,
) -> str | None:
    """Why a request cannot be sent back to manual review, if it cannot.

    Args:
        service (VerificationService): Verification service.
        config (dict[str, Any]): Cog configuration.
        guild_id (int): Guild of the interaction.
        request (VerificationRequest | None): Request looked up by public ID.

    Returns:
        str | None: Message for the moderator, or None when the review may proceed.
    """
    if not request or request.guild_id != guild_id:
        return config.get(ConfigKey.REQUEST_NOT_FOUND_MESSAGE) or "Request not found."
    if not is_auto_rejected(request):
        return "This verification was not auto-rejected."
    latest = await service.get_latest_by_user(guild_id=guild_id, user_id=request.user_id)
    if not latest or latest.id != request.id:
        return "Only the user's latest verification can be reviewed."
    return None


async def _revert_for_review(
    session: AsyncSession,
    guild: discord.Guild,
    config: dict[str, Any],
    service: VerificationService,
    request: VerificationRequest,
) -> bool:
    """Revert the request to pending review and refresh the mod and tracker messages.

    Args:
        session (AsyncSession): Database session.
        guild (discord.Guild): Guild of the request.
        config (dict[str, Any]): Cog configuration.
        service (VerificationService): Verification service.
        request (VerificationRequest): Auto-rejected request.

    Returns:
        bool: False if the request could not be reverted.
    """
    # Save the original rejection reason before it gets cleared
    original_rejection_reason = request.rejection_reason
    if not await service.revert_to_pending_review(request_id=request.id, guild_name=guild.name):
        return False

    await update_mod_message_for_manual_review(
        guild=guild,
        request=request,
        config=config,
        public_id=request.public_id,
        original_rejection_reason=original_rejection_reason,
    )
    await session.commit()

    await update_tracker_message(
        guild=guild,
        config=config,
        verification_service=service,
        config_service=ConfigService(session=session),
    )
    await session.commit()
    return True


async def handle_review(
    cog: VerificationCogHandlers,
    interaction: discord.Interaction,
    public_id: str,
) -> None:
    """Handle review of an auto-rejected verification.

    Allows moderators to manually review a verification that was
    auto-rejected, putting it back in pending state.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        interaction (discord.Interaction): Moderator interaction.
        public_id (str): Public request ID (NanoID).
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    if not await cog._is_cog_enabled(interaction.guild.id):
        return

    if not await authorize_and_defer(
        cog=cog,
        interaction=interaction,
        permission_error_key=ConfigKey.NO_PERMISSION_REJECT_MESSAGE,
        permission_error_default="You do not have permission to review verifications.",
        ephemeral=True,
    ):
        return

    # Serialized per request, see handle_accept
    async with (
        cog._request_locks.acquire(public_id),
        cog.bot.database.session() as session,
    ):
        config_service = ConfigService(session=session)
        config = await cog._get_all_config(
            guild_id=interaction.guild.id, config_service=config_service
        )

        verification_service = VerificationService(session=session)
        request = await verification_service.get_by_public_id(public_id=public_id)
        refusal = await review_refusal(
            service=verification_service,
            config=config,
            guild_id=interaction.guild.id,
            request=request,
        )
        if refusal or not request:
            await interaction.followup.send(content=refusal or "Request not found.", ephemeral=True)
            return

        reverted = await _revert_for_review(
            session=session,
            guild=interaction.guild,
            config=config,
            service=verification_service,
            request=request,
        )
        if not reverted:
            await interaction.followup.send(
                content="Could not revert the verification.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            content=f"Verification of {request.username} set for manual review.",
            ephemeral=True,
        )
