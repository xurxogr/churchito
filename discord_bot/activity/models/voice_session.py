"""Model for voice sessions.

A session is one stretch of a member being counted in a tracked voice
channel during a war. ``duration_minutes`` is refreshed periodically while
the session is open so a crash loses at most one flush interval.
"""

from datetime import datetime
from typing import override

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from discord_bot.common.models import Base

TAG_MAX_LENGTH = 50
CHANNEL_NAME_MAX_LENGTH = 100


class VoiceSession(Base):
    """A counted stay of a member in a tracked voice channel."""

    __tablename__ = "voice_sessions"
    # Totals read (war_id, user_id); the flush, the war end and the startup
    # recovery read (war_id, ended_at IS NULL)
    __table_args__ = (
        Index("ix_voice_session_war_user", "war_id", "user_id"),
        Index("ix_voice_session_war_ended", "war_id", "ended_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tag: Mapped[str] = mapped_column(String(TAG_MAX_LENGTH), nullable=False)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    channel_name: Mapped[str] = mapped_column(String(CHANNEL_NAME_MAX_LENGTH), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    @override
    def __repr__(self) -> str:
        """String representation.

        Returns:
            str: String representation of the session
        """
        return (
            f"<VoiceSession(id={self.id}, war_id={self.war_id}, "
            f"user_id={self.user_id}, tag={self.tag!r})>"
        )

    @property
    def is_open(self) -> bool:
        """Whether the member is still being counted.

        Returns:
            bool: True while ended_at is unset
        """
        return self.ended_at is None
