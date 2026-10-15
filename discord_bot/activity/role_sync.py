"""Discord side of the activity role rules: grant a role to a set of members, or take it back.

Members are edited one at a time so the library's rate limit handling has
room to breathe; the caller gets a report instead of an exception per member.
"""

import logging
from typing import NamedTuple

import discord

logger = logging.getLogger(__name__)

ROLE_GRANT_REASON = "Activity: reached the required voice hours"
ROLE_REMOVE_REASON = "Activity: roles taken back"
ROLE_STEP_REASON = "Activity: reached a higher step of the ladder"


class GrantReport(NamedTuple):
    """Outcome of granting a role to a set of members."""

    granted: int
    already: int
    failed: int

    @property
    def changed(self) -> bool:
        """Whether anyone actually got the role.

        Returns:
            bool: True when at least one member was granted the role
        """
        return self.granted > 0


async def grant_role(
    *, guild: discord.Guild, role: discord.Role, user_ids: set[int]
) -> GrantReport:
    """Give a role to every listed member who does not hold it yet.

    Members no longer in the guild are skipped silently.

    Args:
        guild (discord.Guild): Guild of the role
        role (discord.Role): Role to grant
        user_ids (set[int]): Members who earned it

    Returns:
        GrantReport: Counts of granted, already holding and failed
    """
    granted = already = failed = 0
    for user_id in sorted(user_ids):
        member = guild.get_member(user_id)
        if member is None:
            continue
        if role in member.roles:
            already += 1
            continue
        try:
            await member.add_roles(role, reason=ROLE_GRANT_REASON)
        except discord.HTTPException as e:
            failed += 1
            logger.error(
                f"[{guild.name}] Activity: cannot grant '{role.name}' to "
                f"'{member.display_name}': {e}"
            )
            continue
        granted += 1
    return GrantReport(granted=granted, already=already, failed=failed)


async def revoke_role(*, guild: discord.Guild, role: discord.Role, user_ids: set[int]) -> int:
    """Take a role from the listed members who hold it.

    Args:
        guild (discord.Guild): Guild of the role
        role (discord.Role): Role to remove
        user_ids (set[int]): Members who must not hold it

    Returns:
        int: Number of members the role was removed from
    """
    removed = 0
    for user_id in sorted(user_ids):
        member = guild.get_member(user_id)
        if member is None or role not in member.roles:
            continue
        try:
            await member.remove_roles(role, reason=ROLE_STEP_REASON)
        except discord.HTTPException as e:
            logger.error(
                f"[{guild.name}] Activity: cannot remove '{role.name}' from "
                f"'{member.display_name}': {e}"
            )
            continue
        removed += 1
    return removed


async def remove_role_from_everyone(*, guild: discord.Guild, role: discord.Role) -> int:
    """Take a role back from every member holding it.

    Args:
        guild (discord.Guild): Guild of the role
        role (discord.Role): Role to remove

    Returns:
        int: Number of members the role was removed from
    """
    removed = 0
    for member in list(role.members):
        try:
            await member.remove_roles(role, reason=ROLE_REMOVE_REASON)
        except discord.HTTPException as e:
            logger.error(
                f"[{guild.name}] Activity: cannot remove '{role.name}' from "
                f"'{member.display_name}': {e}"
            )
            continue
        removed += 1
    return removed
