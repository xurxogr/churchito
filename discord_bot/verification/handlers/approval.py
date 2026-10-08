"""Moderator approval: role changes, user DM and confirmation."""

import logging
from typing import Any, Literal, NamedTuple

import discord

from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.enums import ConfigKey, VerificationType
from discord_bot.verification.formatters import format_message
from discord_bot.verification.handlers.mod_action import (
    _dm_member,
    _publish_decision,
    authorize_and_defer,
    previous_statuses,
    validate_mod_action,
)
from discord_bot.verification.models import VerificationRequest

logger = logging.getLogger(__name__)


class RoleChanges(NamedTuple):
    """Roles to grant/revoke on approval and the approval DM template key."""

    add: list[int]
    remove: list[int]
    message_key: ConfigKey


def approval_role_changes(config: dict[str, Any], verification_type: str) -> RoleChanges:
    """Role changes and DM template that apply when a verification is approved.

    Args:
        config (dict[str, Any]): Cog configuration.
        verification_type (str): Verification type of the request.

    Returns:
        RoleChanges: Roles to add/remove and the approval message key.
    """
    if verification_type == VerificationType.REGULAR:
        return RoleChanges(
            add=config.get(ConfigKey.REGULAR_ROLES_ADD) or [],
            remove=config.get(ConfigKey.REGULAR_ROLES_REMOVE) or [],
            message_key=ConfigKey.APPROVAL_MESSAGE_REGULAR,
        )
    return RoleChanges(
        add=config.get(ConfigKey.ALLY_ROLES_ADD) or [],
        remove=config.get(ConfigKey.ALLY_ROLES_REMOVE) or [],
        message_key=ConfigKey.APPROVAL_MESSAGE_ALLY,
    )


def approval_confirmation(confirmation: str, failed_roles: list[str]) -> str:
    """Moderator confirmation, with a warning when some roles could not be changed.

    Args:
        confirmation (str): Formatted confirmation text.
        failed_roles (list[str]): Failed role changes as "@Role (add|remove)".

    Returns:
        str: Text to send to the moderator.
    """
    if not failed_roles:
        return confirmation
    return (
        f"{confirmation}\n\n"
        f"⚠️ **Warning:** Could not modify some roles: {', '.join(failed_roles)}\n"
        f"Verify that:\n"
        f"• The bot has the **Manage Roles** permission\n"
        f"• The bot's role is **above** these roles in the hierarchy"
    )


async def _change_role(
    member: discord.Member, role: discord.Role, action: Literal["add", "remove"]
) -> bool:
    """Add or remove a single role, reporting permission failures.

    Args:
        member (discord.Member): Member to change.
        role (discord.Role): Role to add or remove.
        action (Literal["add", "remove"]): Whether to add or remove the role.

    Returns:
        bool: True if the change was applied.
    """
    try:
        if action == "add":
            await member.add_roles(role)
        else:
            await member.remove_roles(role)
    except discord.Forbidden as e:
        logger.warning(
            f"Could not {action} role {role.name} ({role.id}): {e}. "
            f"Verify the bot has 'Manage Roles' permission and that "
            f"its role is above @{role.name} in the hierarchy."
        )
        return False
    except discord.HTTPException as e:
        # Report like a Forbidden change: an escaping error (e.g. the role was
        # deleted between the lookup and this call) would roll back the
        # decision after other roles were already applied
        logger.warning(f"Could not {action} role {role.name} ({role.id}): {e}")
        return False
    return True


async def apply_role_changes(
    guild: discord.Guild, member: discord.Member, changes: RoleChanges
) -> list[str]:
    """Grant and revoke the configured roles on an approved member.

    Missing roles are skipped; forbidden changes are collected for the moderator.

    Args:
        guild (discord.Guild): Guild of the member.
        member (discord.Member): Approved member.
        changes (RoleChanges): Roles to add and remove.

    Returns:
        list[str]: Failed changes as "@Role (add|remove)".
    """
    failed: list[str] = []
    steps: list[tuple[Literal["add", "remove"], list[int]]] = [
        ("add", changes.add),
        ("remove", changes.remove),
    ]
    for action, role_ids in steps:
        for role_id in role_ids:
            role = guild.get_role(role_id)
            if not role:
                logger.warning(f"[{guild.name}] Role not found (ID: {role_id})")
                continue
            if not await _change_role(member=member, role=role, action=action):
                failed.append(f"@{role.name} ({action})")
    return failed


async def _grant_approval(
    guild: discord.Guild, config: dict[str, Any], request: VerificationRequest
) -> list[str]:
    """Apply the approval roles and DM the user, if still in the guild.

    Args:
        guild (discord.Guild): Guild of the request.
        config (dict[str, Any]): Cog configuration.
        request (VerificationRequest): Approved request.

    Returns:
        list[str]: Failed role changes as "@Role (add|remove)".
    """
    member = guild.get_member(request.user_id)
    if not member:
        return []
    changes = approval_role_changes(config=config, verification_type=request.verification_type)
    failed_roles = await apply_role_changes(guild=guild, member=member, changes=changes)
    await _dm_member(
        member=member,
        content=format_message(
            template=config.get(changes.message_key),
            username=request.username,
            server_name=guild.name,
        ),
    )
    return failed_roles


async def handle_accept(
    cog: VerificationCogHandlers,
    interaction: discord.Interaction,
    public_id: str,
) -> None:
    """Handle verification approval.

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
        permission_error_key=ConfigKey.NO_PERMISSION_APPROVE_MESSAGE,
        permission_error_default="You do not have permission to approve verifications.",
    ):
        return

    # Serialize decisions per request: validate_mod_action checks the status
    # before the decision commits, so two overlapping moderators would both
    # pass it and both apply their decision (roles, DMs, mod message)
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
        # Captured before approving: the mod message may still show any of these
        previous = previous_statuses(config=config, guild=interaction.guild, request=request)

        await verification_service.approve(
            request_id=request.id,
            reviewer_id=interaction.user.id,
            reviewer_username=interaction.user.name,
            guild_name=interaction.guild.name,
        )
        failed_roles = await _grant_approval(
            guild=interaction.guild, config=config, request=request
        )

        await _publish_decision(
            session=session,
            guild=interaction.guild,
            ctx=ctx,
            moderator=interaction.user,
            status_key=ConfigKey.STATUS_APPROVED,
            color=discord.Color.green(),
            previous=previous,
        )

        confirmation = format_message(
            template=config.get(ConfigKey.MOD_APPROVED_CONFIRMATION)
            or "Verification approved for {username}.",
            username=request.username,
        )
        await interaction.followup.send(
            content=approval_confirmation(confirmation=confirmation, failed_roles=failed_roles),
            ephemeral=True,
        )
