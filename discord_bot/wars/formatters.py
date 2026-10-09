"""Text formatting for the wars cog: placeholders, templates and durations."""

from datetime import datetime, timedelta
from typing import Any

import discord

from discord_bot.common.utils import utc_timestamp
from discord_bot.wars.models import War

MINUTES_PER_HOUR = 60
HOURS_PER_DAY = 24
SECONDS_PER_MINUTE = 60


def format_message(template: str | None, **kwargs: Any) -> str:
    """Replace ``{placeholder}`` tokens in a template.

    Unknown placeholders are left unchanged and None values become an empty
    string.

    Args:
        template (str | None): Message template.
        **kwargs (Any): Placeholder values.

    Returns:
        str: The formatted message, or an empty string without a template.
    """
    if not template:
        return ""

    result = template
    for key, value in kwargs.items():
        result = result.replace("{" + key + "}", "" if value is None else str(value))
    return result


def format_duration(duration: timedelta) -> str:
    """Render a duration as a compact ``3d 4h 12m`` string.

    Seconds are dropped; a span under a minute reads ``<1m``.

    Args:
        duration (timedelta): Span to render; negative spans read as zero.

    Returns:
        str: The human readable duration.
    """
    total_minutes = max(int(duration.total_seconds()) // SECONDS_PER_MINUTE, 0)
    if total_minutes == 0:
        return "<1m"

    days, rest = divmod(total_minutes, HOURS_PER_DAY * MINUTES_PER_HOUR)
    hours, minutes = divmod(rest, MINUTES_PER_HOUR)
    parts = [
        f"{days}d" if days else "",
        f"{hours}h" if hours else "",
        f"{minutes}m" if minutes else "",
    ]
    return " ".join(part for part in parts if part)


def _member_name(guild: discord.Guild, user_id: int | None) -> str | None:
    """Display name of a guild member, or ``Unknown(<id>)`` when they left.

    Args:
        guild (discord.Guild): Guild to resolve the member in.
        user_id (int | None): Member ID, or None when unset.

    Returns:
        str | None: The name, or None when there is no user.
    """
    if user_id is None:
        return None
    member = guild.get_member(user_id)
    return member.display_name if member else f"Unknown({user_id})"


def _format_timestamp(value: datetime | None) -> tuple[str | None, str | None]:
    """Absolute and relative renderings of a timestamp.

    Args:
        value (datetime | None): Timestamp, or None when unset.

    Returns:
        tuple[str | None, str | None]: ``YYYY-MM-DD HH:MM`` and a Discord
            relative timestamp, both None when there is no value.
    """
    if value is None:
        return None, None
    return value.strftime("%Y-%m-%d %H:%M"), f"<t:{utc_timestamp(value)}:R>"


def build_war_context(*, war: War, guild: discord.Guild, now: datetime) -> dict[str, Any]:
    """Placeholder values describing a war for templates and embeds.

    Args:
        war (War): The war to describe.
        guild (discord.Guild): Guild the war belongs to.
        now (datetime): Reference time for the status and the duration.

    Returns:
        dict[str, Any]: Placeholder name to value, matching ``WAR_PLACEHOLDERS``.
    """
    started_at, started_at_relative = _format_timestamp(war.started_at)
    ended_at, ended_at_relative = _format_timestamp(war.ended_at)
    return {
        "name": war.name,
        "number": war.number,
        "faction": war.faction,
        "winner_faction": war.winner_faction,
        "result": war.result.value.capitalize(),
        "status": war.status_at(now).value.capitalize(),
        "duration": format_duration(war.duration_at(now)),
        "started_by": _member_name(guild=guild, user_id=war.started_by),
        "started_by_mention": f"<@{war.started_by}>",
        "started_at": started_at,
        "started_at_relative": started_at_relative,
        "ended_by": _member_name(guild=guild, user_id=war.ended_by),
        "ended_by_mention": f"<@{war.ended_by}>" if war.ended_by is not None else None,
        "ended_at": ended_at,
        "ended_at_relative": ended_at_relative,
    }
