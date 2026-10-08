"""Shared plumbing of moderator decisions: authorization, validation and publishing."""

import logging
from typing import Any, NamedTuple

import discord
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import has_any_role
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.enums import ConfigKey, VerificationStatus
from discord_bot.verification.formatters import format_message
from discord_bot.verification.handlers.mod_messages import (
    update_mod_message_status,
    update_tracker_message,
)
from discord_bot.verification.handlers.utils import get_ready_for_approval_status
from discord_bot.verification.models import VerificationRequest
from discord_bot.verification.service import VerificationService

logger = logging.getLogger(__name__)


class ModActionContext(NamedTuple):
    """Validated context for moderation actions."""

    config: dict[str, Any]
    request: VerificationRequest
    service: VerificationService


async def authorize_and_defer(
    cog: VerificationCogHandlers,
    interaction: discord.Interaction,
    permission_error_key: ConfigKey,
    permission_error_default: str,
    ephemeral: bool = False,
) -> bool:
    """Check moderator permission and acknowledge the click before any waiting.

    Discord expires an unacknowledged interaction after a few seconds, so the
    defer must happen BEFORE waiting on the per-request lock: a moderator
    clicking while another decision is still in flight would otherwise see
    "interaction failed" instead of the "already processed" notice.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        interaction (discord.Interaction): Moderator interaction.
        permission_error_key (ConfigKey): Permission error message key.
        permission_error_default (str): Default message if not configured.
        ephemeral (bool): Whether the deferred response is ephemeral.

    Returns:
        bool: True when the moderator may proceed and the click was acknowledged.
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False

    async with cog.bot.database.session() as session:
        config_service = ConfigService(session=session)
        config = await cog._get_all_config(
            guild_id=interaction.guild.id, config_service=config_service
        )

    if not has_any_role(member=interaction.user, role_ids=config.get(ConfigKey.MOD_ROLES) or []):
        await interaction.response.send_message(
            content=config.get(permission_error_key) or permission_error_default,
            ephemeral=True,
        )
        return False

    try:
        await interaction.response.defer(ephemeral=ephemeral)
    except discord.HTTPException as e:
        logger.warning(f"[{interaction.guild.name}] Mod action click expired before defer: {e}")
        return False
    return True


async def validate_mod_action(
    cog: VerificationCogHandlers,
    interaction: discord.Interaction,
    public_id: str,
    session: AsyncSession,
) -> ModActionContext | None:
    """Validate and prepare context for moderation actions.

    The caller must have passed ``authorize_and_defer`` first: permission is
    already checked and the interaction deferred. This performs the
    validations that need the per-request lock:
    - Get the request
    - Verify it exists and is pending review

    Args:
        cog (VerificationCogHandlers): Cog instance.
        interaction (discord.Interaction): Moderator interaction.
        public_id (str): Public request ID (NanoID).
        session (AsyncSession): Database session.

    Returns:
        ModActionContext | None: Validated context or None if any validation failed.
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return None

    config_service = ConfigService(session=session)
    config = await cog._get_all_config(guild_id=interaction.guild.id, config_service=config_service)

    verification_service = VerificationService(session=session)
    request = await verification_service.get_by_public_id(public_id=public_id)

    if not request or request.guild_id != interaction.guild.id:
        await interaction.followup.send(
            content=config.get(ConfigKey.REQUEST_NOT_FOUND_MESSAGE) or "Request not found.",
            ephemeral=True,
        )
        return None

    if request.status != VerificationStatus.PENDING_REVIEW:
        await interaction.followup.send(
            content=config.get(ConfigKey.REQUEST_ALREADY_PROCESSED_MESSAGE)
            or "This request has already been processed.",
            ephemeral=True,
        )
        return None

    return ModActionContext(config=config, request=request, service=verification_service)


def previous_statuses(
    config: dict[str, Any], guild: discord.Guild, request: VerificationRequest
) -> list[str]:
    """Status texts the mod message may show right before a moderator decision.

    The message can be at "pending review", "ready for approval" (OCR passed) or
    still at the auto-rejected status when a review did not update it.

    Args:
        config (dict[str, Any]): Cog configuration.
        guild (discord.Guild): Guild of the request.
        request (VerificationRequest): Request being decided.

    Returns:
        list[str]: Ready-for-approval, pending-review and auto-rejected texts.
    """
    pending_review = config.get(ConfigKey.STATUS_PENDING_REVIEW) or "⏳ Pending review"
    ready_for_approval = get_ready_for_approval_status(config=config, guild=guild)
    auto_rejected = format_message(
        template=config.get(ConfigKey.STATUS_REJECTED),
        moderator="Auto",
        moderator_display_name="Auto",
        reason=request.rejection_reason or "",
    )
    return [ready_for_approval, pending_review, auto_rejected]


async def _dm_member(member: discord.Member, content: str) -> None:
    """DM the member, ignoring delivery failures.

    Args:
        member (discord.Member): Member to notify.
        content (str): Message text.
    """
    try:
        await member.send(content=content)
    except discord.Forbidden:
        pass
    except discord.HTTPException as e:
        # Best effort: a rendered template pushed over the 2000-character DM
        # limit by its placeholders (e.g. a 500-character rejection reason)
        # must not crash the handler — the decision would be rolled back
        # AFTER the approval roles were already applied, and the same reason
        # would fail again on every retry
        logger.warning(f"Could not DM the decision to {member.name}: {e}")


async def _publish_decision(
    session: AsyncSession,
    guild: discord.Guild,
    ctx: ModActionContext,
    moderator: discord.Member,
    status_key: ConfigKey,
    color: discord.Color,
    previous: list[str],
    **status_values: str,
) -> None:
    """Commit the decision, then update the mod message and refresh the tracker.

    Args:
        session (AsyncSession): Database session.
        guild (discord.Guild): Guild of the request.
        ctx (ModActionContext): Validated action context.
        moderator (discord.Member): Moderator who decided.
        status_key (ConfigKey): Template key of the new status text.
        color (discord.Color): Embed color for the decision.
        previous (list[str]): Status texts the message may currently show.
        **status_values (str): Extra placeholders for the status template.
    """
    status = format_message(
        template=ctx.config.get(status_key),
        moderator=moderator.name,
        moderator_display_name=moderator.display_name,
        **status_values,
    )
    # The decision already happened on Discord (roles granted or rejection
    # DM sent), so persist it BEFORE editing the mod message: a failing edit
    # must not roll back an approval into a request another moderator could
    # still reject
    await session.commit()

    await update_mod_message_status(
        guild=guild,
        request=ctx.request,
        config=ctx.config,
        status=status,
        color=color,
        previous_statuses=previous,
    )

    await update_tracker_message(
        guild=guild,
        config=ctx.config,
        verification_service=ctx.service,
        config_service=ConfigService(session=session),
    )
    await session.commit()
