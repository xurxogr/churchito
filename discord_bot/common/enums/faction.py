"""Factions a war can be fought by.

Foxhole has two factions; the values are the display names so they can go
straight into messages and slash command choices. A per-guild game setting
(Foxhole, Anvil…) will later decide which factions a guild gets offered.
"""

from enum import StrEnum


class Faction(StrEnum):
    """Playable factions."""

    WARDEN = "Warden"
    COLONIAL = "Colonial"
