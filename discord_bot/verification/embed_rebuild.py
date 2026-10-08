"""Rebuild pending moderation embeds after a template configuration change."""

import asyncio
import logging
from typing import Any

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import utc_timestamp
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey, VerificationStatus, VerificationType
from discord_bot.verification.formatters import (
    build_mod_embed_sections,
    create_mod_embeds,
    format_message,
    get_verification_type_display,
)
from discord_bot.verification.handlers import (
    build_initial_check_statuses,
    get_ready_for_approval_status,
)
from discord_bot.verification.service import VerificationService
from discord_bot.verification.views import ModReviewView

logger = logging.getLogger(__name__)

# Discord allows 5 message edits per 5 seconds per channel
_EDIT_DELAY_SECONDS = 1.2


async def rebuild_pending_embeds_for_guild(
    *, cog: VerificationCogHandlers, guild: discord.Guild
) -> None:
    """Rebuild the pending verification embeds of a guild.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild (discord.Guild): Guild whose embeds to rebuild.
    """
    async with cog.bot.database.session() as session:
        service = VerificationService(session=session)
        pending = await service.get_pending_with_mod_messages()

        guild_requests = [r for r in pending if r.guild_id == guild.id]
        logger.debug(
            f"[{guild.name}] Verifications with mod embed: "
            f"{len(guild_requests)} of {len(pending)} total"
        )
        if not guild_requests:
            return

        config_service = ConfigService(session=session)
        config = await config_service.get_all_config(guild_id=guild.id, cog_name=COG_NAME)

        mod_channel_id = config.get(ConfigKey.MOD_NOTIFICATION_CHANNEL)
        if not mod_channel_id:
            return

        mod_channel = guild.get_channel(mod_channel_id)
        if not isinstance(mod_channel, discord.TextChannel):
            return

        rebuilt_count = 0
        for i, request in enumerate(guild_requests):
            if i > 0:
                await asyncio.sleep(_EDIT_DELAY_SECONDS)

            try:
                rebuilt = await rebuild_single_embed(
                    cog=cog,
                    guild=guild,
                    channel=mod_channel,
                    request=request,
                    config=config,
                )
                if rebuilt:
                    rebuilt_count += 1
            except Exception as e:
                logger.error(f"[{guild.name}] Error rebuilding embed for request {request.id}: {e}")

        logger.debug(
            f"[{guild.name}] Rebuild completed: {rebuilt_count}/{len(guild_requests)} embeds"
        )


def _extract_extra_content(
    *, mod_message: discord.Message, config: dict[str, Any], guild: discord.Guild
) -> str:
    """Get the content a mod embed carries after its status line (e.g. OCR results).

    The ready-for-approval status must be formatted: the embed contains it
    with ``{roles}`` substituted, so the raw template would never match.

    Args:
        mod_message (discord.Message): Current moderation message.
        config (dict[str, Any]): Cog configuration.
        guild (discord.Guild): Guild of the request.

    Returns:
        str: Content after the last status line, or an empty string.
    """
    if not mod_message.embeds:
        return ""
    current_content = mod_message.embeds[0].description or ""

    status_texts = [
        config.get(ConfigKey.STATUS_AWAITING_SCREENSHOTS) or "",
        config.get(ConfigKey.STATUS_PENDING_REVIEW) or "",
        get_ready_for_approval_status(config=config, guild=guild),
    ]

    last_status_end = -1
    for status_text in status_texts:
        if status_text and status_text in current_content:
            end_pos = current_content.rfind(status_text) + len(status_text)
            last_status_end = max(last_status_end, end_pos)

    if 0 < last_status_end < len(current_content):
        return current_content[last_status_end:].strip()
    return ""


def _build_review_view(
    *, request: Any, config: dict[str, Any], type_display: str
) -> ModReviewView | None:
    """Build the accept/reject view for a request pending review.

    Args:
        request (VerificationRequest): Verification request.
        config (dict[str, Any]): Cog configuration.
        type_display (str): Verification type display name.

    Returns:
        ModReviewView | None: The view, or None while screenshots are still pending.
    """
    if request.status != VerificationStatus.PENDING_REVIEW:
        return None
    accept_label = format_message(
        template=config.get(ConfigKey.ACCEPT_BUTTON_TEXT) or "Accept",
        verification_type=type_display,
    )
    return ModReviewView(
        public_id=request.public_id,
        accept_label=accept_label,
        reject_label=config.get(ConfigKey.REJECT_BUTTON_TEXT) or "Reject",
    )


async def rebuild_single_embed(
    *,
    cog: VerificationCogHandlers,
    guild: discord.Guild,
    channel: discord.TextChannel,
    request: Any,
    config: dict[str, Any],
) -> bool:
    """Rebuild a single pending verification embed.

    Regenerates the template with the current configuration while preserving
    the extra content after the status line and the screenshot embeds.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild (discord.Guild): Guild of the message.
        channel (discord.TextChannel): Moderation channel.
        request (VerificationRequest): Verification request.
        config (dict[str, Any]): Cog configuration.

    Returns:
        bool: True if rebuilt successfully.
    """
    if not request.mod_message_id:
        return False

    try:
        mod_message = await channel.fetch_message(request.mod_message_id)
    except discord.NotFound:
        logger.warning(f"[{guild.name}] Mod message not found: {request.mod_message_id}")
        return False

    extra_content = _extract_extra_content(mod_message=mod_message, config=config, guild=guild)

    verification_type = VerificationType(request.verification_type)
    type_display = get_verification_type_display(verification_type=verification_type, config=config)
    if request.status == VerificationStatus.PENDING_SCREENSHOTS:
        status_text = config.get(ConfigKey.STATUS_AWAITING_SCREENSHOTS) or ""
    else:
        status_text = config.get(ConfigKey.STATUS_PENDING_REVIEW) or ""

    member = guild.get_member(request.user_id)
    user_mention = member.mention if member else f"<@{request.user_id}>"

    async with cog.bot.database.session() as session:
        history = await VerificationService(session=session).get_user_history(
            guild_id=request.guild_id,
            user_id=request.user_id,
        )
    past_requests = [r for r in history if r.id != request.id]
    additional_sections, sections_context = build_mod_embed_sections(
        config=config,
        player_info=request.player_info,
        past_requests=past_requests,
    )

    main_embeds = create_mod_embeds(
        verification_type=verification_type,
        config=config,
        username=request.username,
        user_mention=user_mention,
        user_display_name=member.display_name if member else request.username,
        user_id=request.user_id,
        status=status_text,
        created_at=request.created_at.strftime("%Y-%m-%d %H:%M"),
        created_at_relative=f"<t:{utc_timestamp(request.created_at)}:R>",
        guild=guild,
        member=member,
        additional_content=extra_content,
        additional_sections=additional_sections,
        sections_context=sections_context,
        api_status="",
        steam_profile_url=request.steam_profile_url or "",
        **build_initial_check_statuses(),
    )

    # Screenshot embeds are the ones carrying an image
    screenshot_embeds = [e for e in mod_message.embeds if e.image and e.image.url]
    view = _build_review_view(request=request, config=config, type_display=type_display)

    await mod_message.edit(embeds=[*main_embeds, *screenshot_embeds], view=view)
    logger.debug(f"[{guild.name}] Embed rebuilt for request {request.id}")
    return True
