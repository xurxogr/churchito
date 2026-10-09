"""Tests for the shared Faction enum."""

import pytest

from discord_bot.common.enums.faction import Faction
from discord_bot.common.enums.game import Game


class TestFaction:
    """Display values, API values and parsing."""

    def test_values_are_display_names(self) -> None:
        """The enum value is what messages and slash command choices show."""
        assert [faction.value for faction in Faction] == [
            "Warden",
            "Colonial",
            "Remnants",
            "Ancients",
            "Pagans",
        ]

    def test_api_value_is_the_external_api_spelling(self) -> None:
        """The OCR API speaks in lowercase names."""
        assert Faction.WARDEN.api_value == "warden"
        assert Faction.COLONIAL.api_value == "colonial"
        assert Faction.REMNANTS.api_value == "remnants"

    @pytest.mark.parametrize(
        ("game", "expected"),
        [
            (Game.FOXHOLE, (Faction.WARDEN, Faction.COLONIAL)),
            (Game.ANVIL, (Faction.REMNANTS, Faction.ANCIENTS, Faction.PAGANS)),
            (Game.NONE, ()),
        ],
    )
    def test_for_game_returns_that_game_factions(
        self, game: Game, expected: tuple[Faction, ...]
    ) -> None:
        """Each game offers only its own factions; no game offers none."""
        assert Faction.for_game(game) == expected

    def test_every_faction_belongs_to_one_game(self) -> None:
        """No faction is left out of the mapping or shared between games."""
        assigned = [faction for game in Game for faction in Faction.for_game(game)]

        assert sorted(assigned) == sorted(Faction)

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("warden", Faction.WARDEN),
            ("colonial", Faction.COLONIAL),
            (" COLONIAL ", Faction.COLONIAL),
            ("Warden", Faction.WARDEN),
            ("wardens", Faction.WARDEN),
        ],
    )
    def test_from_api_value_parses_known_spellings(self, text: str, expected: Faction) -> None:
        """Case, whitespace, the display name and the legacy plural are all accepted."""
        assert Faction.from_api_value(text) == expected

    @pytest.mark.parametrize("text", ["", "   ", "neutral", None])
    def test_from_api_value_returns_none_for_unknown(self, text: str | None) -> None:
        """Anything else is not a faction."""
        assert Faction.from_api_value(text) is None

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("colonial", "Colonial"),
            ("wardens", "Warden"),
            ("pagans", "Pagans"),
            ("Something else", "Something else"),
            ("", ""),
            (None, ""),
        ],
    )
    def test_display_name_of_prettifies_known_factions(
        self, text: str | None, expected: str
    ) -> None:
        """Known spellings show the display name; anything else is shown as stored."""
        assert Faction.display_name_of(text) == expected
