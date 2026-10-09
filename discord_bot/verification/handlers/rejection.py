"""Moderator rejection: reason selector, user DM and confirmation."""

import logging
from typing import Any

import discord

from discord_bot.common.enums.faction import Faction
from discord_bot.common.utils import has_any_role
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.enums import ConfigKey, VerificationType
from discord_bot.verification.formatters import format_message, get_verification_type_display
from discord_bot.verification.handlers.mod_action import (
    _dm_member,
    _publish_decision,
    authorize_and_defer,
    previous_statuses,
    validate_mod_action,
)
from discord_bot.verification.models import VerificationRequest
from discord_bot.verification.service import VerificationService
from discord_bot.verification.views import RejectionReasonView

logger = logging.getLogger(__name__)


REJECTION_REASON_KEYS: tuple[ConfigKey, ...] = (
    ConfigKey.REJECT_WRONG_CAPTURES,
    ConfigKey.REJECT_NAME_MISMATCH,
    ConfigKey.REJECT_HAS_REGIMENT,
    ConfigKey.REJECT_TIME_DIFF,
    ConfigKey.REJECT_WRONG_SHARD,
    ConfigKey.REJECT_WRONG_FACTION,
    ConfigKey.REJECT_STEAM_PRIVATE,
)


def _rejection_reason(config: dict[str, Any], key: ConfigKey) -> str | None:
    """Configured rejection reason for a key, with shard/faction filled in.

    Args:
        config (dict[str, Any]): Cog configuration.
        key (ConfigKey): Rejection reason key.

    Returns:
        str | None: The reason, or None when unset or missing its expected value.
    """
    reason = config.get(key) or ""
    if not reason.strip():
        return None
    if key == ConfigKey.REJECT_WRONG_SHARD:
        expected_shard = config.get(ConfigKey.VERIFICATION_SHARD) or ""
        return reason.replace("{shard}", expected_shard) if expected_shard else None
    if key == ConfigKey.REJECT_WRONG_FACTION:
        expected_faction = Faction.display_name_of(config.get(ConfigKey.VERIFICATION_FACTION))
        return reason.replace("{faction}", expected_faction) if expected_faction else None
    return reason


def build_rejection_reasons(config: dict[str, Any]) -> list[str]:
    """Rejection reasons offered in the selector, in canonical order.

    Args:
        config (dict[str, Any]): Cog configuration.

    Returns:
        list[str]: Non-empty reasons; shard/faction ones only when configured.
    """
    reasons = (_rejection_reason(config=config, key=key) for key in REJECTION_REASON_KEYS)
    return [reason for reason in reasons if reason is not None]


def build_rejection_view(public_id: str, config: dict[str, Any]) -> RejectionReasonView:
    """Rejection reason selector with all configurable texts resolved.

    Args:
        public_id (str): Public request ID (NanoID).
        config (dict[str, Any]): Cog configuration.

    Returns:
        RejectionReasonView: The selector view.
    """
    return RejectionReasonView(
        public_id=public_id,
        reasons=build_rejection_reasons(config),
        other_label=config.get(ConfigKey.REJECTION_OTHER_LABEL) or "Other reason...",
        other_description=config.get(ConfigKey.REJECTION_OTHER_DESCRIPTION)
        or "Write a custom reason",
        placeholder=config.get(ConfigKey.REJECTION_SELECT_PLACEHOLDER)
        or "Select the rejection reason...",
        modal_title=config.get(ConfigKey.REJECTION_MODAL_TITLE) or "Rejection Reason",
        modal_label=config.get(ConfigKey.REJECTION_MODAL_LABEL) or "Reason",
        modal_placeholder=config.get(ConfigKey.REJECTION_MODAL_PLACEHOLDER)
        or "Explain why the verification is being rejected...",
    )


async def show_rejection_select(
    cog: VerificationCogHandlers,
    interaction: discord.Interaction,
    public_id: str,
) -> None:
    """Show rejection reason selector.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        interaction (discord.Interaction): Moderator interaction.
        public_id (str): Public request ID (NanoID).
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    guild_id = interaction.guild.id

    if not await cog._is_cog_enabled(guild_id):
        return

    config = await cog._get_all_config(guild_id)

    if not has_any_role(member=interaction.user, role_ids=config.get(ConfigKey.MOD_ROLES) or []):
        await interaction.response.send_message(
            content="You do not have permission to reject verifications.",
            ephemeral=True,
        )
        return

    async with cog.bot.database.session() as session:
        verification_service = VerificationService(session=session)
        request = await verification_service.get_by_public_id(public_id=public_id)

        if not request or request.guild_id != guild_id:
            not_found_msg = config.get(ConfigKey.REQUEST_NOT_FOUND_MESSAGE) or "Request not found."
            await interaction.response.send_message(content=not_found_msg, ephemeral=True)
            return

    await interaction.response.send_message(
        content=config.get(ConfigKey.REJECTION_SELECT_MESSAGE) or "Select the rejection reason:",
        view=build_rejection_view(public_id=public_id, config=config),
        ephemeral=True,
    )


async def _notify_rejection(
    guild: discord.Guild, config: dict[str, Any], request: VerificationRequest, reason: str
) -> None:
    """DM the rejection reason to the user, if still in the guild.

    Args:
        guild (discord.Guild): Guild of the request.
        config (dict[str, Any]): Cog configuration.
        request (VerificationRequest): Rejected request.
        reason (str): Rejection reason.
    """
    member = guild.get_member(request.user_id)
    if not member:
        return
    type_display = get_verification_type_display(
        verification_type=VerificationType(request.verification_type), config=config
    )
    await _dm_member(
        member=member,
        content=format_message(
            template=config.get(ConfigKey.REJECTION_MESSAGE),
            username=request.username,
            server_name=guild.name,
            verification_type=type_display,
            reason=reason,
        ),
    )


async def handle_reject(
    cog: VerificationCogHandlers,
    interaction: discord.Interaction,
    public_id: str,
    reason: str,
) -> None:
    """Handle verification rejection.

    Args:
        cog (VerificationCogHandlers): Cog instance.
        interaction (discord.Interaction): Moderator interaction.
        public_id (str): Public request ID (NanoID).
        reason (str): Rejection reason.
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    if not await cog._is_cog_enabled(interaction.guild.id):
        return

    if not await authorize_and_defer(
        cog=cog,
        interaction=interaction,
        permission_error_key=ConfigKey.NO_PERMISSION_REJECT_MESSAGE,
        permission_error_default="You do not have permission to reject verifications.",
    ):
        return

    # Serialized per request, see handle_accept
    async with (
        cog._request_locks.acquire(public_id),
        cog.bot.database.session() as session,
    ):
        ctx = await validate_mod_action(
            cog=cog, interaction=interaction, public_id=public_id, session=session
        )
        if not ctx:
            return

        config, request, verification_service = ctx
        # Captured before rejecting: the mod message may still show any of these
        previous = previous_statuses(config=config, guild=interaction.guild, request=request)

        await verification_service.reject(
            request_id=request.id,
            reviewer_id=interaction.user.id,
            reviewer_username=interaction.user.name,
            reason=reason,
            guild_name=interaction.guild.name,
        )
        await _notify_rejection(
            guild=interaction.guild, config=config, request=request, reason=reason
        )

        await _publish_decision(
            session=session,
            guild=interaction.guild,
            ctx=ctx,
            moderator=interaction.user,
            status_key=ConfigKey.STATUS_REJECTED,
            color=discord.Color.red(),
            previous=previous,
            reason=reason,
        )

        confirmation = format_message(
            template=config.get(ConfigKey.MOD_REJECTED_CONFIRMATION)
            or "Verification rejected for {username}.",
            username=request.username,
        )
        await interaction.followup.send(content=confirmation, ephemeral=True)
