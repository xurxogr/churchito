"""Moderator votes on a purge: authorizations and cancellations.

Both buttons run under the per-record vote lock: two overlapping votes would
otherwise read the same list and the second write would overwrite the first
one (lost vote).
"""

import logging
from typing import Any

import discord

from discord_bot.common.utils import delete_message, has_any_role
from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey, PurgeStatus, PurgeType
from discord_bot.purge.formatters import format_message
from discord_bot.purge.guild_config import get_admin_roles_for_purge, get_required_reactions
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.scheduler import get_cancel_pending_deadline
from discord_bot.purge.service import PurgeService

logger = logging.getLogger(__name__)

_AUTHORIZABLE_STATUSES = frozenset({PurgeStatus.PENDING, PurgeStatus.AUTHORIZED})
_CANCELLABLE_STATUSES = frozenset(
    {PurgeStatus.PENDING, PurgeStatus.AUTHORIZED, PurgeStatus.CANCEL_PENDING}
)


async def _load_record_for_vote(
    *,
    interaction: discord.Interaction,
    purge_service: PurgeService,
    public_id: str,
    guild: discord.Guild,
    user: discord.Member,
    config: dict[str, Any],
    allowed_statuses: frozenset[PurgeStatus],
    inactive_text: str,
) -> PurgeRecord | None:
    """Load the purge a vote targets and check the voter may act on it.

    Every rejection is answered on the interaction.

    Args:
        interaction (discord.Interaction): Deferred button interaction.
        purge_service (PurgeService): Purge service.
        public_id (str): Public ID of the purge record.
        guild (discord.Guild): Guild the button was clicked in.
        user (discord.Member): Member who clicked.
        config (dict[str, Any]): Cog configuration.
        allowed_statuses (frozenset[PurgeStatus]): Statuses that accept the vote.
        inactive_text (str): Answer when the status does not accept the vote.

    Returns:
        PurgeRecord | None: The record when the vote may proceed, None otherwise.
    """
    record = await purge_service.get_by_public_id(public_id)
    if not record or record.guild_id != guild.id:
        await interaction.followup.send("Purge not found.", ephemeral=True)
        return None

    admin_roles = get_admin_roles_for_purge(config=config, purge_type=PurgeType(record.purge_type))
    if not has_any_role(member=user, role_ids=admin_roles):
        await interaction.followup.send(
            config.get(ConfigKey.MOD_NO_PERMISSION_TEXT, "No permissions."),
            ephemeral=True,
        )
        return None

    if record.status not in allowed_statuses:
        await interaction.followup.send(inactive_text, ephemeral=True)
        return None

    return record


async def handle_authorize(
    *, cog: PurgeCogHandlers, interaction: discord.Interaction, public_id: str
) -> None:
    """Handle an authorization vote.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        interaction (discord.Interaction): Button interaction.
        public_id (str): Public ID of the purge record (NanoID).
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    guild = interaction.guild
    user = interaction.user

    await interaction.response.defer()

    config = await cog._get_config(guild.id)

    async with cog._vote_locks.acquire(public_id), cog.bot.database.session() as session:
        purge_service = PurgeService(session)

        record = await _load_record_for_vote(
            interaction=interaction,
            purge_service=purge_service,
            public_id=public_id,
            guild=guild,
            user=user,
            config=config,
            allowed_statuses=_AUTHORIZABLE_STATUSES,
            inactive_text="This purge is no longer active.",
        )
        if record is None:
            return

        # No toggle: an authorization cannot be withdrawn
        if user.id in record.authorized_by:
            await interaction.followup.send(
                "You have already authorized this purge.", ephemeral=True
            )
            return

        record = await purge_service.add_authorization(purge_id=record.id, user_id=user.id)
        if not record:
            return

        logger.info(
            f"[{guild.name}] Authorization added to purge {record.id} by {user.display_name}"
        )

        required = get_required_reactions(cog=cog, config=config)
        authorized_count = len(record.authorized_by)

        log_template = config.get(
            ConfigKey.LOG_AUTHORIZED, "**{user}** authorized ({auth_count}/{required})"
        )
        log_message = format_message(
            template=log_template,
            user=user.display_name,
            auth_count=str(authorized_count),
            required=str(required),
        )
        await cog._send_log(
            guild=guild, config=config, public_id=record.public_id, message=log_message
        )

        if authorized_count >= required and record.status == PurgeStatus.PENDING:
            updated_record = await cog._authorize_purge(
                guild=guild,
                record=record,
                config=config,
                purge_service=purge_service,
                session=session,
            )
            if updated_record:
                record = updated_record

        await cog._update_mod_message(guild=guild, record=record, config=config)

        await session.commit()

        await interaction.followup.send(
            f"Authorization added. ({authorized_count}/{required})", ephemeral=True
        )


async def handle_cancel(
    *, cog: PurgeCogHandlers, interaction: discord.Interaction, public_id: str
) -> None:
    """Handle a cancellation vote.

    Cancellation requires the same number of votes as authorization. The
    first vote on an AUTHORIZED purge parks it in CANCEL_PENDING until the
    votes arrive or the timeout reverts it.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        interaction (discord.Interaction): Button interaction.
        public_id (str): Public ID of the purge record (NanoID).
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    guild = interaction.guild
    user = interaction.user

    await interaction.response.defer()

    config = await cog._get_config(guild.id)

    async with cog._vote_locks.acquire(public_id), cog.bot.database.session() as session:
        purge_service = PurgeService(session)

        record = await _load_record_for_vote(
            interaction=interaction,
            purge_service=purge_service,
            public_id=public_id,
            guild=guild,
            user=user,
            config=config,
            allowed_statuses=_CANCELLABLE_STATUSES,
            inactive_text="This purge cannot be cancelled.",
        )
        if record is None:
            return

        if user.id in record.cancelled_by:
            await interaction.followup.send(
                "You have already voted to cancel this purge.", ephemeral=True
            )
            return

        record = await purge_service.add_cancellation(purge_id=record.id, user_id=user.id)
        if not record:
            return

        logger.info(
            f"[{guild.name}] Cancellation vote added to purge {record.id} by {user.display_name}"
        )

        required = get_required_reactions(cog=cog, config=config)
        cancel_count = len(record.cancelled_by)

        # First vote on an AUTHORIZED purge parks it in CANCEL_PENDING (except
        # in test mode with required=1, which goes directly to CANCELLED)
        if record.status == PurgeStatus.AUTHORIZED and cancel_count < required:
            record = await _mark_cancel_pending(
                cog=cog, guild=guild, record=record, config=config, purge_service=purge_service
            )
            if record is None:
                return

        if cancel_count < required:
            await cog._update_mod_message(guild=guild, record=record, config=config)
            await session.commit()
            await interaction.followup.send(
                f"Cancellation vote added. ({cancel_count}/{required})", ephemeral=True
            )
            return

        record = await purge_service.update_status(purge_id=record.id, status=PurgeStatus.CANCELLED)
        if not record:
            return

        await _finish_cancellation(cog=cog, guild=guild, user=user, record=record, config=config)
        await session.commit()
        await interaction.followup.send("Purge cancelled.", ephemeral=True)


async def _mark_cancel_pending(
    *,
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    purge_service: PurgeService,
) -> PurgeRecord | None:
    """Move an AUTHORIZED purge to CANCEL_PENDING and track its deadline.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        purge_service (PurgeService): Purge service.

    Returns:
        PurgeRecord | None: Updated record, or None if the update failed.
    """
    updated = await purge_service.update_status(
        purge_id=record.id, status=PurgeStatus.CANCEL_PENDING
    )
    if not updated:
        return None

    timeout_minutes = config.get(ConfigKey.MOD_REACTION_TIMEOUT, 1)
    cancel_expires_at = get_cancel_pending_deadline(
        timeout_minutes=timeout_minutes, scheduled_for=updated.scheduled_for
    )
    if cancel_expires_at:
        cog._cancel_pending_purges[guild.id] = (updated.id, cancel_expires_at)

    logger.info(f"[{guild.name}] Purge {updated.id} in CANCEL_PENDING status")
    return updated


async def _finish_cancellation(
    *,
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    user: discord.Member,
    record: PurgeRecord,
    config: dict[str, Any],
) -> None:
    """Clean up after a purge reached CANCELLED: log, tracking, roles and messages.

    Args:
        cog (PurgeCogHandlers): Purge cog.
        guild (discord.Guild): Discord guild.
        user (discord.Member): Member whose vote cancelled the purge.
        record (PurgeRecord): Cancelled purge record.
        config (dict[str, Any]): Cog configuration.
    """
    logger.info(f"[{guild.name}] Purge {record.id} cancelled")

    log_template = config.get(ConfigKey.LOG_CANCELLED, "Cancelled by **{user}**")
    log_message = format_message(template=log_template, user=user.display_name)
    await cog._send_log(guild=guild, config=config, public_id=record.public_id, message=log_message)

    cog._active_purges.pop(guild.id, None)
    cog._authorized_purges.pop(guild.id, None)
    cog._cancel_pending_purges.pop(guild.id, None)

    await _remove_reaction_role(guild=guild, record=record, config=config)

    if record.user_message_id and record.user_channel_id:
        await delete_message(
            guild=guild,
            channel_id=record.user_channel_id,
            message_id=record.user_message_id,
        )

    # Remove the buttons, show cancelled, and drop the message after retention
    await cog._update_mod_message(guild=guild, record=record, config=config, remove_view=True)
    cog._maybe_schedule_mod_message_deletion(record=record, config=config)


async def _remove_reaction_role(
    *, guild: discord.Guild, record: PurgeRecord, config: dict[str, Any]
) -> None:
    """Take the reaction role back from every member who confirmed.

    Args:
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Cancelled purge record.
        config (dict[str, Any]): Cog configuration.
    """
    reaction_role_id = config.get(ConfigKey.USER_REACTION_ROLE)
    if not reaction_role_id or not record.confirmed_by:
        return
    role = guild.get_role(reaction_role_id)
    if not role:
        return

    for confirmed_user_id in record.confirmed_by:
        member = guild.get_member(confirmed_user_id)
        if member and role in member.roles:
            try:
                await member.remove_roles(role)
            except discord.HTTPException:
                logger.warning(f"Could not remove role {role.name} from {member.name}")
