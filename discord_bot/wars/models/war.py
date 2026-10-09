"""Model for wars.

A war is the time window the other cogs (activity, tasks) attach to. Only
the dates and factions are stored: status and result are derived so they
can never drift from the data.
"""

from datetime import datetime, timedelta
from typing import override

from sqlalchemy import BigInteger, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from discord_bot.common.models import Base
from discord_bot.common.utils.time import ensure_utc
from discord_bot.wars.enums import WarResult, WarStatus

WAR_NAME_MAX_LENGTH = 100
FACTION_MAX_LENGTH = 50


class War(Base):
    """A war of a guild, started and ended by hand."""

    __tablename__ = "wars"
    # The active-war lookup is (guild_id, ended_at IS NULL); the history
    # listing is (guild_id ORDER BY started_at)
    __table_args__ = (
        Index("ix_war_guild_ended", "guild_id", "ended_at"),
        Index("ix_war_guild_started", "guild_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(WAR_NAME_MAX_LENGTH), nullable=False)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    faction: Mapped[str | None] = mapped_column(String(FACTION_MAX_LENGTH), nullable=True)
    winner_faction: Mapped[str | None] = mapped_column(String(FACTION_MAX_LENGTH), nullable=True)
    started_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @override
    def __repr__(self) -> str:
        """String representation.

        Returns:
            str: String representation of the war
        """
        return f"<War(id={self.id}, guild_id={self.guild_id}, name={self.name!r})>"

    @property
    def is_active(self) -> bool:
        """Whether the war has not ended yet.

        Returns:
            bool: True while ended_at is unset
        """
        return self.ended_at is None

    def status_at(self, now: datetime) -> WarStatus:
        """Lifecycle state at a point in time.

        Args:
            now (datetime): Reference instant (timezone-aware)

        Returns:
            WarStatus: Pending before the start, ended once ended_at is set, active otherwise
        """
        if self.ended_at is not None:
            return WarStatus.ENDED
        if ensure_utc(self.started_at) > now:
            return WarStatus.PENDING
        return WarStatus.ACTIVE

    @property
    def result(self) -> WarResult:
        """Outcome for the guild, comparing its faction with the winner.

        Returns:
            WarResult: Unknown unless both factions are recorded
        """
        if not self.faction or not self.winner_faction:
            return WarResult.UNKNOWN
        if self.faction.casefold() == self.winner_faction.casefold():
            return WarResult.VICTORY
        return WarResult.DEFEAT

    def duration_at(self, now: datetime) -> timedelta:
        """Elapsed time of the war.

        Args:
            now (datetime): Reference instant used while the war is still active

        Returns:
            timedelta: Start to end, or start to now; zero before the start
        """
        end = ensure_utc(self.ended_at) if self.ended_at is not None else now
        return max(end - ensure_utc(self.started_at), timedelta(0))
