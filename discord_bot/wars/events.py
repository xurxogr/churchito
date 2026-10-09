"""Event payloads the wars cog publishes on the EventBus.

Subscribers (activity, tasks) get plain values, never ORM objects, so they
can read them after the originating session is closed.
"""

from typing import Any

from discord_bot.wars.models import War


def war_event_payload(war: War) -> dict[str, Any]:
    """Serialize a war for ``WAR_STARTED`` / ``WAR_ENDED`` events.

    Args:
        war (War): The war that started or ended.

    Returns:
        dict[str, Any]: Scalar fields of the war.
    """
    return {
        "war_id": war.id,
        "guild_id": war.guild_id,
        "name": war.name,
        "number": war.number,
        "faction": war.faction,
        "winner_faction": war.winner_faction,
        "started_by": war.started_by,
        "started_at": war.started_at,
        "ended_by": war.ended_by,
        "ended_at": war.ended_at,
    }
