"""Factions a war can be fought by.

Foxhole has two factions; the values are the display names so they can go
straight into messages and slash command choices. The external OCR API and
the stored verification config use the lowercase spelling from ``api_value``.
A per-guild game setting (Foxhole, Anvil…) will later decide which factions
a guild gets offered.
"""

from enum import StrEnum

# Spellings older guild configs stored before the enum existed.
LEGACY_API_VALUES: dict[str, str] = {"wardens": "warden"}


class Faction(StrEnum):
    """Playable factions."""

    WARDEN = "Warden"
    COLONIAL = "Colonial"

    @property
    def api_value(self) -> str:
        """Spelling used by the OCR API and the stored verification config.

        Returns:
            str: Lowercase singular name, e.g. ``"warden"``.
        """
        return self.value.lower()

    @classmethod
    def from_api_value(cls, text: str | None) -> Faction | None:
        """Parse an API or config spelling, tolerating case, spaces and legacy values.

        Args:
            text (str | None): Faction as the API returned it or as the config stored it.

        Returns:
            Faction | None: The matching faction, or None when the text is not one.
        """
        if not text:
            return None
        normalized = text.strip().lower()
        normalized = LEGACY_API_VALUES.get(normalized, normalized)
        for faction in cls:
            if faction.api_value == normalized:
                return faction
        return None
