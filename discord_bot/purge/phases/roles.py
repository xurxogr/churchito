"""Role helpers shared by the cleaning and promotion phases."""

import logging

import discord

logger = logging.getLogger(__name__)


def member_role_ids(guild: discord.Guild, member: discord.Member) -> list[int]:
    """Return the member's role IDs, excluding @everyone.

    Args:
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member to inspect.

    Returns:
        list[int]: Role IDs in the order Discord reports them.
    """
    return [r.id for r in member.roles if r != guild.default_role]


def replacement_roles(
    guild: discord.Guild,
    member: discord.Member,
    remove_ids: set[int] | None,
    add_ids: list[int],
) -> list[discord.Role]:
    """Compute the full role list a member should end up with.

    Roles the bot cannot manage (at or above its top role, or managed by an
    integration/boost) are never removed or added: ``member.edit`` would reject
    the whole change otherwise, leaving the member untouched. They are kept as
    they are and logged.

    Args:
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member whose roles are being changed.
        remove_ids (set[int] | None): Role IDs to drop; ``None`` drops every role.
        add_ids (list[int]): Role IDs to add (unknown IDs are ignored).

    Returns:
        list[discord.Role]: Kept roles followed by newly added ones.
    """
    kept: list[discord.Role] = []
    unmanageable: list[str] = []
    for role in member.roles:
        if role == guild.default_role:
            continue
        drop = remove_ids is None or role.id in remove_ids
        if drop and not role.is_assignable():
            unmanageable.append(role.name)
            drop = False
        if not drop:
            kept.append(role)

    for rid in add_ids:
        added = guild.get_role(rid)
        if added is None or added in kept:
            continue
        if not added.is_assignable():
            unmanageable.append(added.name)
            continue
        kept.append(added)

    if unmanageable:
        logger.warning(
            f"[{guild.name}] Skipping roles the bot cannot manage for {member.name}: "
            f"{', '.join(unmanageable)}"
        )
    return kept


async def set_member_roles(
    guild: discord.Guild,
    member: discord.Member,
    roles: list[discord.Role],
    what: str,
) -> bool:
    """Replace a member's roles with a single API call, tolerating failures.

    Discord's ``add_roles``/``remove_roles`` each issue their own request, so
    a remove-then-add sequence costs two rate-limited calls per member and can
    leave the member half-changed if the second one fails. One ``edit`` applies
    the whole change atomically. The call is skipped when nothing would change.

    Args:
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member to update.
        roles (list[discord.Role]): Complete role list to apply (without @everyone).
        what (str): Short description of the action for log messages.

    Returns:
        bool: True if the roles were applied (or already matched), False on API error.
    """
    if {r.id for r in roles} == set(member_role_ids(guild=guild, member=member)):
        return True
    try:
        await member.edit(roles=roles)
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Could not {what} for {member.name}: missing permissions")
        return False
    except discord.HTTPException as e:
        logger.warning(f"[{guild.name}] Could not {what} for {member.name}: {e}")
        return False
    return True


def refreshed_member(guild: discord.Guild, member: discord.Member) -> discord.Member:
    """Return the cached member after a role edit, falling back to the given one.

    Args:
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member just edited.

    Returns:
        discord.Member: Up-to-date member object.
    """
    return guild.get_member(member.id) or member
