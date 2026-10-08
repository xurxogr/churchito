"""Utilities for verification handlers."""

from datetime import datetime, timedelta
from typing import Any

import discord

from discord_bot.common.utils import utc_timestamp
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.formatters import build_mod_embed_sections, format_message
from discord_bot.verification.models import VerificationRequest
from discord_bot.verification.service import VerificationService

# API error messages based on status code (422 is handled separately as invalid images)
API_ERROR_MESSAGES: dict[int, str] = {
    401: "API key required or invalid",
    413: "Image exceeds maximum upload size",
    429: "Rate limit exceeded",
    500: "Internal processing error",
}


def calculate_expires_timestamp(created_at: datetime, timeout_minutes: int) -> str:
    """Calculate expiration timestamp for the {expires} placeholder.

    Args:
        created_at (datetime): Request creation date.
        timeout_minutes (int): Configured timeout minutes.

    Returns:
        str: Discord relative timestamp (e.g.: "<t:1234567890:R>") or empty string.
    """
    if timeout_minutes <= 0:
        return ""
    expires_at = created_at + timedelta(minutes=timeout_minutes)
    return f"<t:{utc_timestamp(expires_at)}:R>"


def get_api_error_message(status_code: int) -> str:
    """Get human-readable error message for API status code.

    Args:
        status_code (int): HTTP status code from API.

    Returns:
        str: Error message string.
    """
    if status_code in API_ERROR_MESSAGES:
        return API_ERROR_MESSAGES[status_code]
    return f"API Error (code: {status_code})"


def create_screenshot_embeds(url1: str | None, url2: str | None) -> list[discord.Embed]:
    """Create embeds to display screenshots.

    Creates embeds with the same base URL so Discord displays them
    as thumbnails in a row instead of stacked large images.

    Args:
        url1 (str | None): URL of the first screenshot.
        url2 (str | None): URL of the second screenshot.

    Returns:
        list[discord.Embed]: List of embeds with the images.
    """
    embeds = []
    # Use a common URL so Discord displays images in a row
    # This is a Discord trick: embeds with the same url are grouped visually
    common_url = "https://discord.com"

    if url1:
        embed1 = discord.Embed(url=common_url)
        embed1.set_image(url=url1)
        embeds.append(embed1)

    if url2:
        embed2 = discord.Embed(url=common_url)
        embed2.set_image(url=url2)
        embeds.append(embed2)

    return embeds


def get_ready_for_approval_status(
    config: dict[str, Any],
    guild: discord.Guild,
) -> str:
    """Get the 'ready for approval' status text including roles.

    Args:
        config (dict[str, Any]): Cog configuration.
        guild (discord.Guild): Guild to get roles from.

    Returns:
        str: Formatted status text.
    """
    mod_role_ids = config.get(ConfigKey.MOD_ROLES) or []
    role_mentions = []

    for role_id in mod_role_ids:
        role = guild.get_role(role_id)
        if role:
            role_mentions.append(role.mention)

    roles_text = ", ".join(role_mentions) if role_mentions else "moderators"

    status_template = config.get(ConfigKey.STATUS_READY_FOR_APPROVAL) or ""
    return format_message(template=status_template, roles=roles_text)


async def get_embed_additional_sections(
    request: VerificationRequest,
    config: dict[str, Any],
    verification_service: VerificationService,
    player_info: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Get additional sections (player info + history) for the embed.

    Args:
        request (VerificationRequest): Verification request.
        config (dict[str, Any]): Cog configuration.
        verification_service (VerificationService): Verification service.
        player_info (dict[str, Any] | None): Player info (if None, uses request.player_info).

    Returns:
        tuple[list[dict[str, Any]], dict[str, Any] | None]: Additional sections and context.
    """
    if player_info is None:
        player_info = request.player_info

    history = await verification_service.get_user_history(
        guild_id=request.guild_id,
        user_id=request.user_id,
    )
    past_requests = [r for r in history if r.id != request.id]

    return build_mod_embed_sections(
        config=config,
        player_info=player_info,
        past_requests=past_requests,
    )


def get_pending_status_texts(*, config: dict[str, Any], guild: discord.Guild) -> list[str]:
    """Get every status line a pending request may currently show.

    Used when a request is cancelled from an unknown state: the mod message
    replaces whichever of these lines it contains.

    Args:
        config (dict[str, Any]): Cog configuration.
        guild (discord.Guild): Guild to resolve moderator roles from.

    Returns:
        list[str]: Ready-for-approval, pending-review and awaiting-screenshots texts.
    """
    awaiting_status = config.get(ConfigKey.STATUS_AWAITING_SCREENSHOTS) or "⏳ Awaiting screenshots"
    pending_review_status = config.get(ConfigKey.STATUS_PENDING_REVIEW) or "⏳ Pending review"
    return [
        get_ready_for_approval_status(config=config, guild=guild),
        pending_review_status,
        awaiting_status,
    ]
