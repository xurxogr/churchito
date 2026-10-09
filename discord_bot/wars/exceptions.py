"""Domain errors of the wars cog."""

from discord_bot.wars.models import War


class WarError(Exception):
    """Base class for war domain errors."""


class WarAlreadyActiveError(WarError):
    """A war cannot start while another one is active in the guild."""

    def __init__(self, war: War) -> None:
        """Initialize the error.

        Args:
            war (War): The war that is already active
        """
        super().__init__(f"War {war.name!r} is already active in guild {war.guild_id}")
        self.war = war


class NoActiveWarError(WarError):
    """There is no active war to act on in the guild."""

    def __init__(self, guild_id: int) -> None:
        """Initialize the error.

        Args:
            guild_id (int): Guild without an active war
        """
        super().__init__(f"No active war in guild {guild_id}")
        self.guild_id = guild_id
