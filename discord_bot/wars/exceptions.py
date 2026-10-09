"""Domain errors of the wars cog."""

from datetime import datetime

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


class WarNumberNotHigherError(WarError):
    """A new war must carry a number above every war the guild recorded."""

    def __init__(self, *, number: int, last_number: int) -> None:
        """Initialize the error.

        Args:
            number (int): Number the user asked for
            last_number (int): Highest number already recorded in the guild
        """
        super().__init__(f"War number {number} is not above the last recorded war {last_number}")
        self.number = number
        self.last_number = last_number


class WarDateInFutureError(WarError):
    """A war cannot start or end at an instant that has not happened yet."""

    def __init__(self, date: datetime) -> None:
        """Initialize the error.

        Args:
            date (datetime): The rejected instant
        """
        super().__init__(f"War date {date.isoformat()} is in the future")
        self.date = date


class WarEndBeforeStartError(WarError):
    """A war cannot end at or before the instant it started."""

    def __init__(self, *, war: War, ended_at: datetime) -> None:
        """Initialize the error.

        Args:
            war (War): The war being ended
            ended_at (datetime): The rejected end instant
        """
        super().__init__(
            f"War {war.name!r} cannot end at {ended_at.isoformat()}, "
            f"it started at {war.started_at.isoformat()}"
        )
        self.war = war
        self.ended_at = ended_at
