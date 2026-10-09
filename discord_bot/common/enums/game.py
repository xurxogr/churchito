"""Game a guild plays.

Chosen per guild in the bot settings. Modules that depend on the game
(verification screenshots, faction choices, catalogs) read it from there.
The values are what the guild config stores, so they must not change.
"""

from enum import StrEnum


class Game(StrEnum):
    """Games a guild can be set up for."""

    NONE = "none"
    FOXHOLE = "foxhole"
    ANVIL = "anvil"

    @property
    def display_name(self) -> str:
        """Name shown to users.

        Returns:
            str: Title-cased value, e.g. ``"Foxhole"``
        """
        return self.value.title()


# Foxhole is what every guild ran before the setting existed
DEFAULT_GAME = Game.FOXHOLE

# Where the dashboard stores the game: the bot settings
BOT_COG_NAME = "bot"
GAME_KEY = "game"
