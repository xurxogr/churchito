"""Enumerations for the wars cog."""

from enum import StrEnum


class WarStatus(StrEnum):
    """Lifecycle state of a war, derived from its dates."""

    PENDING = "pending"
    ACTIVE = "active"
    ENDED = "ended"


class WarResult(StrEnum):
    """Outcome of a war for the guild, derived from the factions."""

    UNKNOWN = "unknown"
    VICTORY = "victory"
    DEFEAT = "defeat"
