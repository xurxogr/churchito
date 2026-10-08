"""Promotion phase: role promotions and the default promotion."""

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


def build_promotion_map(promotions: list[dict[str, Any]]) -> dict[int, int]:
    """Build the from_role_id → to_role_id map from the configured promotions.

    Args:
        promotions (list[dict[str, Any]]): Promotion entries with ``from_role``/``to_role``.

    Returns:
        dict[int, int]: Promotion map (legacy string IDs are coerced to int).
    """
    promotion_map: dict[int, int] = {}
    for promo in promotions:
        from_role = promo.get("from_role")
        to_role = promo.get("to_role")
        if from_role and to_role:
            promotion_map[int(from_role)] = int(to_role)
    return promotion_map


async def _promote_member(
    ctx: PhaseContext,
    member: discord.Member,
    from_role: discord.Role,
    to_role: discord.Role,
    in_affected: bool,
    purge_service: UserResultSink,
    purge_id: int,
) -> discord.Member:
    """Promote one member from ``from_role`` to ``to_role`` and record it.

    If ``from_role`` is an affected role it is swapped for ``to_role``;
    otherwise ``to_role`` is simply added.

    Args:
        ctx (PhaseContext): Phase context.
        member (discord.Member): Member to promote.
        from_role (discord.Role): Source role.
        to_role (discord.Role): Target role.
        in_affected (bool): Whether the source role is an affected role.
        purge_service (UserResultSink): Where to record the per-user result.
        purge_id (int): Purge ID.

    Returns:
        discord.Member: The refreshed member.
    """
    roles_before = member_role_ids(guild=ctx.guild, member=member)
    target_roles = replacement_roles(
        guild=ctx.guild,
        member=member,
        remove_ids={from_role.id} if in_affected else set(),
        add_ids=[to_role.id],
    )
    await set_member_roles(guild=ctx.guild, member=member, roles=target_roles, what="promote")

    member = refreshed_member(guild=ctx.guild, member=member)
    await purge_service.add_user_result(
        purge_id=purge_id,
        user_id=member.id,
        action_type="promoted",
        roles_before=roles_before,
        roles_after=member_role_ids(guild=ctx.guild, member=member),
        in_affected_group=in_affected,
    )
    append_log(
        ctx=ctx,
        min_level=2,
        key=ConfigKey.EXEC_MSG_USER_PROMOTED,
        default="  ↳ ⬆️ Promoted: {user} ({from_role} → {to_role})",
        user=member.display_name,
        from_role=from_role.name,
        to_role=to_role.name,
    )
    return member


async def _apply_role_promotions(
    ctx: PhaseContext,
    promotion_map: dict[int, int],
    affected_roles: list[int],
    confirmed_users: set[int],
    purge_service: UserResultSink,
    purge_id: int,
) -> tuple[int, int, set[int]]:
    """Promote confirmed members holding a mapped source role.

    Args:
        ctx (PhaseContext): Phase context.
        promotion_map (dict[int, int]): from_role_id → to_role_id.
        affected_roles (list[int]): Affected role IDs.
        confirmed_users (set[int]): Confirmed user IDs.
        purge_service (UserResultSink): Where to record per-user results.
        purge_id (int): Purge ID.

    Returns:
        tuple[int, int, set[int]]: (promoted_in_group, promoted_not_in_group, promoted_users)
    """
    promoted_in_group = 0
    promoted_not_in_group = 0
    promoted_users: set[int] = set()

    for from_role_id, to_role_id in promotion_map.items():
        from_role = ctx.guild.get_role(from_role_id)
        to_role = ctx.guild.get_role(to_role_id)
        if not from_role or not to_role:
            continue
        append_log(
            ctx=ctx,
            min_level=2,
            key=ConfigKey.EXEC_MSG_PROMOTION_ROLE,
            default="📈 Promoting {from_role} → {to_role}...",
            from_role=from_role.name,
            to_role=to_role.name,
        )
        in_affected = from_role_id in affected_roles
        for member in from_role.members:
            if member.id not in confirmed_users or member.id in promoted_users:
                continue
            member = await _promote_member(
                ctx=ctx,
                member=member,
                from_role=from_role,
                to_role=to_role,
                in_affected=in_affected,
                purge_service=purge_service,
                purge_id=purge_id,
            )
            promoted_users.add(member.id)
            if in_affected:
                promoted_in_group += 1
            else:
                promoted_not_in_group += 1

    return promoted_in_group, promoted_not_in_group, promoted_users


async def _promote_member_default(
    ctx: PhaseContext,
    member: discord.Member,
    default_role: discord.Role,
    purge_service: UserResultSink,
    purge_id: int,
) -> None:
    """Add the default promotion role to a member and record it.

    Args:
        ctx (PhaseContext): Phase context.
        member (discord.Member): Member to promote.
        default_role (discord.Role): Default promotion role.
        purge_service (UserResultSink): Where to record the per-user result.
        purge_id (int): Purge ID.
    """
    guild = ctx.guild
    roles_before = member_role_ids(guild=guild, member=member)
    try:
        await member.add_roles(default_role)
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Could not apply role to non-affected user: {member.name}")
    except discord.HTTPException as e:
        logger.warning(
            f"[{guild.name}] Could not apply role to non-affected user {member.name}: {e}"
        )

    member = refreshed_member(guild=guild, member=member)
    await purge_service.add_user_result(
        purge_id=purge_id,
        user_id=member.id,
        action_type="promoted",
        roles_before=roles_before,
        roles_after=member_role_ids(guild=guild, member=member),
        in_affected_group=False,
    )
    append_log(
        ctx=ctx,
        min_level=2,
        key=ConfigKey.EXEC_MSG_USER_PROMOTED_DEFAULT,
        default="  ↳ ⬆️ Promoted: {user} (→ {role})",
        user=member.display_name,
        role=default_role.name,
    )


async def _apply_default_promotion(
    ctx: PhaseContext,
    default_role: discord.Role,
    confirmed_users: set[int],
    skip_users: set[int],
    purge_service: UserResultSink,
    purge_id: int,
) -> set[int]:
    """Give the default promotion to confirmed users that got no other promotion.

    Args:
        ctx (PhaseContext): Phase context.
        default_role (discord.Role): Default promotion role.
        confirmed_users (set[int]): Confirmed user IDs.
        skip_users (set[int]): Users already promoted or cleaned.
        purge_service (UserResultSink): Where to record per-user results.
        purge_id (int): Purge ID.

    Returns:
        set[int]: IDs of the users that received the default promotion.
    """
    append_log(
        ctx=ctx,
        min_level=2,
        key=ConfigKey.EXEC_MSG_PROMOTION_DEFAULT,
        default="📈 Applying default promotion ({role})...",
        role=default_role.name,
    )
    promoted: set[int] = set()
    for user_id in confirmed_users:
        if user_id in skip_users:
            continue
        member = ctx.guild.get_member(user_id)
        if not member:
            continue
        await _promote_member_default(
            ctx=ctx,
            member=member,
            default_role=default_role,
            purge_service=purge_service,
            purge_id=purge_id,
        )
        promoted.add(user_id)

    await update_progress(ctx)
    return promoted


async def execute_promotion_phase(
    cog: PurgeCogHandlers,
    guild: discord.Guild,
    record: PurgeRecord,
    config: dict[str, Any],
    purge_service: UserResultSink,
    purge_id: int,
    affected_roles: list[int],
    promotions: list[dict[str, Any]],
    default_promotion: int | None,
    confirmed_users: set[int],
    processed_users: set[int],
    audit_level: int,
    execution_logs: MutableSequence[str],
) -> tuple[int, int, set[int]]:
    """Execute promotions phase.

    Args:
        cog (PurgeCogHandlers): Cog instance.
        guild (discord.Guild): Discord guild.
        record (PurgeRecord): Purge record.
        config (dict[str, Any]): Cog configuration.
        purge_service (UserResultSink): Where to record per-user results.
        purge_id (int): Purge ID.
        affected_roles (list[int]): Affected role IDs.
        promotions (list[dict[str, Any]]): Promotions list.
        default_promotion (int | None): Default promotion role.
        confirmed_users (set[int]): Confirmed user IDs.
        processed_users (set[int]): Already processed user IDs.
        audit_level (int): Audit level.
        execution_logs (MutableSequence[str]): Execution log lines.

    Returns:
        tuple[int, int, set[int]]: (promoted_in_group, promoted_not_in_group, promoted_users)
    """
    ctx = PhaseContext(
        cog=cog,
        guild=guild,
        record=record,
        config=config,
        audit_level=audit_level,
        execution_logs=execution_logs,
    )
    promoted_in_group, promoted_not_in_group, promoted_users = await _apply_role_promotions(
        ctx=ctx,
        promotion_map=build_promotion_map(promotions),
        affected_roles=affected_roles,
        confirmed_users=confirmed_users,
        purge_service=purge_service,
        purge_id=purge_id,
    )

    default_role = guild.get_role(default_promotion) if default_promotion else None
    if default_role:
        default_promoted = await _apply_default_promotion(
            ctx=ctx,
            default_role=default_role,
            confirmed_users=confirmed_users,
            skip_users=promoted_users | processed_users,
            purge_service=purge_service,
            purge_id=purge_id,
        )
        promoted_users = promoted_users | default_promoted
        promoted_not_in_group += len(default_promoted)

    return promoted_in_group, promoted_not_in_group, promoted_users
