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
