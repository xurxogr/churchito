"""Tests for the shared Game enum."""

from discord_bot.common.enums.game import Game


class TestGame:
    """Stored values of the per-guild game setting."""

    def test_values_are_stable_config_spellings(self) -> None:
        """The value is what the guild config stores, so it must not change."""
        assert [game.value for game in Game] == ["none", "foxhole", "anvil"]
