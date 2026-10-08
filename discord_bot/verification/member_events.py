"""Member leave and role-change handling."""

import logging

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.handlers import update_mod_message_cancelled, update_tracker_message
from discord_bot.verification.handlers.utils import get_pending_status_texts
from discord_bot.verification.handlers.welcome_card import (
    post_welcome_card,
    should_trigger_welcome_card,
)
from discord_bot.verification.service import VerificationService

logger = logging.getLogger(__name__)


async def cancel_verification_on_leave(
    *, cog: VerificationCogHandlers, member: discord.Member
) -> None:
    """Cancel the pending verification of a member who left the guild.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        member (discord.Member): Member who left.
    """
    cog._pending_dm_verifications.pop(member.id, None)

    async with cog.bot.database.session() as session:
        verification_service = VerificationService(session=session)
        pending = await verification_service.get_pending_by_user(
            guild_id=member.guild.id, user_id=member.id
        )
        if not pending:
            return

        config_service = ConfigService(session=session)
        config = await config_service.get_all_config(guild_id=member.guild.id, cog_name=COG_NAME)

        await verification_service.cancel(request_id=pending.id, guild_name=member.guild.name)
        await session.commit()

        await update_mod_message_cancelled(
            guild=member.guild,
            request=pending,
            config=config,
            previous_statuses=get_pending_status_texts(config=config, guild=member.guild),
        )

        await update_tracker_message(
            guild=member.guild,
            config=config,
            verification_service=verification_service,
            config_service=config_service,
        )
        await session.commit()

        logger.info(
            f"[{member.guild.name}] Verification cancelled: user={member.name} (left the server)"
        )


async def _get_welcome_card_gate(
    *, cog: VerificationCogHandlers, guild_id: int
) -> list[int] | None:
    """Get the role IDs required for the welcome card, or None if inactive.

    Served from the config cache: on_member_update fires for every role
    change of every member, so this must not open a database session
    per event.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild_id (int): Guild ID.

    Returns:
        list[int] | None: Required role IDs, or None if the cog or the
            welcome card is disabled.
    """
    snapshot = await cog._config_cache.get(guild_id)
    if not snapshot.enabled or not snapshot.config.get(ConfigKey.WELCOME_CARD_ENABLED):
        return None
    return list(snapshot.config.get(ConfigKey.WELCOME_CARD_REQUIRED_ROLES) or [])


async def post_welcome_card_on_roles_change(
    *, cog: VerificationCogHandlers, before: discord.Member, after: discord.Member
) -> None:
    """Post the welcome card once a member's roles complete the required set.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        before (discord.Member): Member state before the update.
        after (discord.Member): Member state after the update.
    """
    before_role_ids = {role.id for role in before.roles}
    after_role_ids = {role.id for role in after.roles}
    if before_role_ids == after_role_ids:
        return

    try:
        required_role_ids = await _get_welcome_card_gate(cog=cog, guild_id=after.guild.id)
        if required_role_ids is None:
            return

        if not should_trigger_welcome_card(
            before_role_ids=before_role_ids,
            after_role_ids=after_role_ids,
            required_role_ids=required_role_ids,
        ):
            return

        config = await cog._get_all_config(after.guild.id)
        await post_welcome_card(guild=after.guild, config=config, member=after)
    except Exception as e:
        logger.exception(f"[{after.guild.name}] Error in on_member_update: {e}")
