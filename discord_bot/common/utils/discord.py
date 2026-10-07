"""Utilities for Discord operations."""

import logging
from collections.abc import Iterable
from datetime import UTC, datetime

import discord

logger = logging.getLogger(__name__)


def utc_timestamp(dt: datetime) -> int:
    """Convert a datetime to a Unix timestamp, treating naive values as UTC.

    SQLite returns naive datetimes even for timezone-aware columns, and
    ``datetime.timestamp()`` interprets naive values in the host timezone:
    every rendered Discord timestamp would shift by the local UTC offset.

    Args:
        dt (datetime): Datetime to convert, naive (UTC) or timezone-aware.

    Returns:
        int: Unix timestamp in seconds.
    """
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp())


# Valid domains for Discord CDN URLs
DISCORD_CDN_DOMAINS: frozenset[str] = frozenset(
    {
        "cdn.discordapp.com",
        "media.discordapp.net",
    }
)


def is_valid_discord_cdn_url(url: str) -> bool:
    """Verify that a URL is from Discord CDN.

    Args:
        url: URL to verify

    Returns:
        True if it is a valid Discord CDN URL
    """
    if not url:
        return False

    if not url.startswith("https://"):
        return False

    # Extract domain (URL format: https://domain/path)
    domain_part = url[8:]  # Remove "https://"
    domain = domain_part.split("/")[0]
    return domain in DISCORD_CDN_DOMAINS


async def delete_message(
    guild: discord.Guild,
    channel_id: int,
    message_id: int,
) -> bool:
    """Delete a message from a channel.

    Args:
        guild (discord.Guild): Guild where the message is located
        channel_id (int): Channel ID
        message_id (int): Message ID

    Best-effort: every Discord failure is reported through the return value.
    Callers run this after other side effects (a replacement message already
    sent, a decision already recorded), so a transient Discord error must not
    propagate and roll their session back.

    Returns:
        bool: True if deleted, False if it could not be deleted
    """
    channel = guild.get_channel(channel_id)
    if not channel or not isinstance(channel, discord.TextChannel):
        return False

    try:
        # A partial message deletes in one request instead of fetch + delete
        await channel.get_partial_message(message_id).delete()
        logger.info(f"[{guild.name}] Message deleted from #{channel.name}")
        return True
    except discord.NotFound:
        return False
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] No permissions to delete message in #{channel.name}")
        return False
    except discord.HTTPException as e:
        logger.warning(f"[{guild.name}] Could not delete message in #{channel.name}: {e}")
        return False


def has_any_of_roles(member: discord.Member, role_ids: list[int]) -> bool:
    """Check if a member holds at least one of the given roles.

    An empty list grants nothing: cogs whose commands are gated by a
    configured role list use this so that "no roles configured" means
    "nobody may run it".

    Args:
        member (discord.Member): Member to check
        role_ids (list[int]): Role IDs that grant access

    Returns:
        bool: True if the member has any of the roles
    """
    wanted = set(role_ids)
    return any(role.id in wanted for role in member.roles)


def has_any_role(member: discord.Member, role_ids: list[int]) -> bool:
    """Check if a member has any of the specified roles.

    If the role list is empty, checks for manage_guild permission.

    Args:
        member (discord.Member): Member to check
        role_ids (list[int]): Role IDs to check

    Returns:
        bool: True if they have any of the roles or manage_guild if list is empty
    """
    if not role_ids:
        return member.guild_permissions.manage_guild
    return has_any_of_roles(member=member, role_ids=role_ids)


def _role_label(role: discord.Role) -> str:
    """Render a role the way Discord shows it (``@everyone`` keeps its own name).

    Args:
        role (discord.Role): Role to label.

    Returns:
        str: ``@Name`` for regular roles, the raw name for ``@everyone``.
    """
    return role.name if role.is_default() else f"@{role.name}"


def find_unassignable_roles(
    *,
    guild: discord.Guild,
    roles: Iterable[discord.Role],
    actor: discord.Member | None = None,
) -> list[str]:
    """Explain why each role must not be handed out by the bot on behalf of ``actor``.

    Discord refuses to assign ``@everyone``, integration-managed roles and roles at
    or above the bot's top role, so a panel mapping them would silently fail. Roles
    at or above the actor's own top role are rejected too: otherwise anyone allowed
    to edit panels could grant themselves (or others) a role they could never assign
    by hand. The guild owner outranks every role and is exempt from that check.

    Args:
        guild (discord.Guild): Guild the roles belong to.
        roles (Iterable[discord.Role]): Roles about to be mapped.
        actor (discord.Member | None): Member requesting the mapping, if known.

    Returns:
        list[str]: One human-readable problem per rejected role, empty when all are fine.
    """
    bot_top_role = guild.me.top_role if guild.me is not None else None
    actor_top_role = actor.top_role if actor is not None and actor.id != guild.owner_id else None

    problems: list[str] = []
    for role in roles:
        label = _role_label(role)
        if role.is_default():
            problems.append(f"{label} cannot be assigned")
        elif role.managed:
            problems.append(f"{label} is managed by an integration")
        elif bot_top_role is not None and role >= bot_top_role:
            problems.append(f"{label} is above the bot's top role")
        elif actor_top_role is not None and role >= actor_top_role:
            problems.append(f"{label} is above your top role")
    return problems
