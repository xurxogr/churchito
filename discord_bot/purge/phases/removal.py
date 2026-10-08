"""Global removal phase: strip the configured global roles from every member."""

import logging
from collections.abc import MutableSequence
from typing import Any

import discord

from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.phases.context import PhaseContext, append_log, update_progress

logger = logging.getLogger(__name__)


async def _remove_global_roles(
    ctx: PhaseContext, member: discord.Member, roles: list[discord.Role]
) -> bool:
    """Remove the given global roles from a member and log it.

    Args:
        ctx (PhaseContext): Phase context.
        member (discord.Member): Member to update.
        roles (list[discord.Role]): Roles the member currently holds to remove.

    Returns:
        bool: True if the roles were removed.
    """
    try:
        await member.remove_roles(*roles)
    except discord.Forbidden:
        logger.warning(f"[{ctx.guild.name}] Could not remove global roles from {member.name}")
        return False
    except discord.HTTPException as e:
        logger.warning(f"[{ctx.guild.name}] Could not remove global roles from {member.name}: {e}")
        return False
    append_log(
        ctx=ctx,
        min_level=2,
        key=ConfigKey.EXEC_MSG_GLOBAL_REMOVE_USER,
        default="  ↳ 🧹 Roles removed: {user} ({roles})",
        user=member.display_name,
        roles=", ".join(r.name for r in roles),
    )
    return True


async def execute_global_removal_phase(
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    global_roles_to_remove: list[int],
    audit_level: int,
    execution_logs: MutableSequence[str],
) -> int:
    """Execute global role removal phase.

    Removes specified roles from ALL server members,
    regardless of whether they reacted or are in affected roles.

    Args:
        cog (PurgeCogHandlers): Cog instance.
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        global_roles_to_remove (list[int]): Role IDs to remove globally.
        audit_level (int): Audit level.
        execution_logs (MutableSequence[str]): Execution log lines.

    Returns:
        int: Number of users whose roles were removed.
    """
    roles_to_remove: list[discord.Role] = [
        role for rid in global_roles_to_remove if (role := guild.get_role(rid))
    ]
    if not roles_to_remove:
        return 0

    ctx = PhaseContext(
        cog=cog,
        guild=guild,
        record=record,
        config=config,
        audit_level=audit_level,
        execution_logs=execution_logs,
    )
    append_log(
        ctx=ctx,
        min_level=1,
        key=ConfigKey.EXEC_MSG_GLOBAL_REMOVE_START,
        default="🧹 **Removing global roles...**",
    )

    removed_count = 0
    for member in guild.members:
        if member.bot:
            continue
        member_roles = [r for r in roles_to_remove if r in member.roles]
        if not member_roles:
            continue
        if await _remove_global_roles(ctx=ctx, member=member, roles=member_roles):
            removed_count += 1

    await update_progress(ctx)
    return removed_count
