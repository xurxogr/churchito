"""Cleaning phases: strip roles from members who did not confirm."""

import logging
from collections.abc import MutableSequence
from typing import Any

import discord

from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey
from discord_bot.purge.models import PurgeRecord
from discord_bot.purge.phases.context import PhaseContext, append_log, update_progress
from discord_bot.purge.phases.roles import (
    member_role_ids,
    refreshed_member,
    replacement_roles,
    set_member_roles,
)
from discord_bot.purge.results import UserResultSink

logger = logging.getLogger(__name__)


async def apply_cleaning_to_member(
    guild: discord.Guild,
    member: discord.Member,
    roles_to_remove: list[int],
    roles_to_add: list[int],
    purge_service: UserResultSink,
    purge_id: int,
) -> tuple[discord.Member, list[int], list[int]]:
    """Apply role cleaning to a member.

    Args:
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member to clean.
        roles_to_remove (list[int]): Role IDs to remove; empty removes every role.
        roles_to_add (list[int]): Role IDs to add.
        purge_service (UserResultSink): Where to record the per-user result.
        purge_id (int): Purge ID.

    Returns:
        tuple[discord.Member, list[int], list[int]]: Member, roles before, roles after
    """
    roles_before = member_role_ids(guild=guild, member=member)

    target_roles = replacement_roles(
        guild=guild,
        member=member,
        remove_ids=set(roles_to_remove) if roles_to_remove else None,
        add_ids=roles_to_add,
    )
    await set_member_roles(guild=guild, member=member, roles=target_roles, what="clean roles")

    member = refreshed_member(guild=guild, member=member)
    roles_after = member_role_ids(guild=guild, member=member)

    await purge_service.add_user_result(
        purge_id=purge_id,
        user_id=member.id,
        action_type="cleaned",
        roles_before=roles_before,
        roles_after=roles_after,
    )

    return member, roles_before, roles_after


async def _clean_member(
    ctx: PhaseContext,
    member: discord.Member,
    roles_to_remove: list[int],
    roles_to_add: list[int],
    purge_service: UserResultSink,
    purge_id: int,
) -> discord.Member:
    """Clean one member and log it at audit level 2.

    Args:
        ctx (PhaseContext): Phase context.
        member (discord.Member): Member to clean.
        roles_to_remove (list[int]): Role IDs to remove; empty removes every role.
        roles_to_add (list[int]): Role IDs to add.
        purge_service (UserResultSink): Where to record the per-user result.
        purge_id (int): Purge ID.

    Returns:
        discord.Member: The refreshed member.
    """
    member, _, _ = await apply_cleaning_to_member(
        guild=ctx.guild,
        member=member,
        roles_to_remove=roles_to_remove,
        roles_to_add=roles_to_add,
        purge_service=purge_service,
        purge_id=purge_id,
    )
    append_log(
        ctx=ctx,
        min_level=2,
        key=ConfigKey.EXEC_MSG_USER_CLEANED,
        default="  ↳ 🧹 Purged: {user}",
        user=member.display_name,
    )
    return member


async def execute_cleaning_phase(
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    purge_service: UserResultSink,
    purge_id: int,
    affected_roles: list[int],
    roles_to_remove: list[int],
    roles_to_add: list[int],
    confirmed_users: set[int],
    audit_level: int,
    execution_logs: MutableSequence[str],
) -> tuple[int, set[int]]:
    """Execute cleaning phase for non-confirmed users.

    Args:
        cog (PurgeCogHandlers): Cog instance.
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        purge_service (UserResultSink): Where to record per-user results.
        purge_id (int): Purge ID.
        affected_roles (list[int]): Affected role IDs.
        roles_to_remove (list[int]): Role IDs to remove.
        roles_to_add (list[int]): Role IDs to add.
        confirmed_users (set[int]): Confirmed user IDs.
        audit_level (int): Audit level.
        execution_logs (MutableSequence[str]): Execution log lines.

    Returns:
        tuple[int, set[int]]: (cleaned_count, processed_users)
    """
    ctx = PhaseContext(
        cog=cog,
        guild=guild,
        record=record,
        config=config,
        audit_level=audit_level,
        execution_logs=execution_logs,
    )
    processed_users: set[int] = set()

    for role_id in affected_roles:
        role = guild.get_role(role_id)
        if not role:
            continue
        append_log(
            ctx=ctx,
            min_level=2,
            key=ConfigKey.EXEC_MSG_CLEANING_ROLE,
            default="🧹 Applying purge to role {role}...",
            role=role.name,
        )
        for member in role.members:
            if member.id in confirmed_users or member.id in processed_users:
                continue
            member = await _clean_member(
                ctx=ctx,
                member=member,
                roles_to_remove=roles_to_remove,
                roles_to_add=roles_to_add,
                purge_service=purge_service,
                purge_id=purge_id,
            )
            processed_users.add(member.id)
        # Show progress after each role
        await update_progress(ctx)

    return len(processed_users), processed_users


async def execute_global_cleaning_phase(
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    purge_service: UserResultSink,
    purge_id: int,
    excluded_roles: list[int],
    roles_to_remove: list[int],
    roles_to_add: list[int],
    confirmed_users: set[int],
    audit_level: int,
    execution_logs: MutableSequence[str],
) -> tuple[int, set[int]]:
    """Execute global cleaning phase for non-confirmed users.

    Affects ALL members except bots, confirmed users and those with excluded roles.

    Args:
        cog (PurgeCogHandlers): Cog instance.
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        purge_service (UserResultSink): Where to record per-user results.
        purge_id (int): Purge ID.
        excluded_roles (list[int]): Excluded role IDs.
        roles_to_remove (list[int]): Role IDs to remove.
        roles_to_add (list[int]): Role IDs to add.
        confirmed_users (set[int]): Confirmed user IDs.
        audit_level (int): Audit level.
        execution_logs (MutableSequence[str]): Execution log lines.

    Returns:
        tuple[int, set[int]]: (cleaned_count, processed_users)
    """
    ctx = PhaseContext(
        cog=cog,
        guild=guild,
        record=record,
        config=config,
        audit_level=audit_level,
        execution_logs=execution_logs,
    )
    excluded_role_objs: set[discord.Role] = {
        role for rid in excluded_roles if (role := guild.get_role(rid))
    }
    append_log(
        ctx=ctx,
        min_level=1,
        key=ConfigKey.EXEC_MSG_CLEANING_START,
        default="🧹 **Applying global purge...**",
    )

    processed_users: set[int] = set()
    for member in guild.members:
        if member.bot or member.id in confirmed_users or member.id in processed_users:
            continue
        if any(role in excluded_role_objs for role in member.roles):
            continue
        member = await _clean_member(
            ctx=ctx,
            member=member,
            roles_to_remove=roles_to_remove,
            roles_to_add=roles_to_add,
            purge_service=purge_service,
            purge_id=purge_id,
        )
        processed_users.add(member.id)

    await update_progress(ctx)
    return len(processed_users), processed_users
