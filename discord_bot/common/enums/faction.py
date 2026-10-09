"""Factions a war can be fought by.

Each game has its own factions (``Faction.for_game``): Foxhole has Wardens and
Colonials, Anvil has Remnants, Ancients and Pagans. The values are the display
names so they can go straight into messages and slash command choices. The
external OCR API and the stored verification config use the lowercase spelling
from ``api_value``.
"""

from enum import StrEnum

from discord_bot.common.enums.game import Game

# Spellings older guild configs stored before the enum existed.
LEGACY_API_VALUES: dict[str, str] = {"wardens": "warden"}


class Faction(StrEnum):
    """Playable factions of every supported game."""

    # Foxhole
    WARDEN = "Warden"
    COLONIAL = "Colonial"
    # Anvil
    REMNANTS = "Remnants"
    ANCIENTS = "Ancients"
    PAGANS = "Pagans"

    @property
    def api_value(self) -> str:
        """Spelling used by the OCR API and the stored verification config.

        Returns:
            str: Lowercase name, e.g. ``"warden"``.
        """
        return self.value.lower()

    @classmethod
    def for_game(cls, game: Game) -> tuple[Faction, ...]:
        """Factions a guild playing ``game`` gets offered.

        Args:
            game (Game): Game the guild plays.

        Returns:
            tuple[Faction, ...]: The game's factions in display order, empty without a game.
        """
        return GAME_FACTIONS[game]

    @classmethod
    def display_name_of(cls, text: str | None) -> str:
        """Name to show in messages for a stored faction.

        Args:
            text (str | None): Faction as the API returned it or as the config stored it.

        Returns:
            str: The display name when the text is a known faction, else the text as is.
        """
        faction = cls.from_api_value(text)
        return faction.value if faction else text or ""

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


GAME_FACTIONS: dict[Game, tuple[Faction, ...]] = {
    Game.NONE: (),
    Game.FOXHOLE: (Faction.WARDEN, Faction.COLONIAL),
    Game.ANVIL: (Faction.REMNANTS, Faction.ANCIENTS, Faction.PAGANS),
}
