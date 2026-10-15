"""Model for text credits.

A credit is the time one message in a tracked text channel counts for,
under one tag, during a war. A member earns at most one credit per tag
every cooldown, so writing a lot in a row is worth the same as one message.
Only the fact that a message was sent is stored, never its content.
"""

from datetime import datetime
from typing import override

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from discord_bot.activity.models.voice_session import TAG_MAX_LENGTH
from discord_bot.common.models import Base


class TextCredit(Base):
    """Minutes a member earned by writing in a tracked text channel."""

    __tablename__ = "text_credits"
    # Totals read (war_id, user_id), like the voice sessions
    __table_args__ = (Index("ix_text_credit_war_user", "war_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tag: Mapped[str] = mapped_column(String(TAG_MAX_LENGTH), nullable=False)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    credited_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)

    @override
    def __repr__(self) -> str:
        """String representation.

        Returns:
            str: String representation of the credit
        """
        return (
            f"<TextCredit(id={self.id}, war_id={self.war_id}, "
            f"user_id={self.user_id}, tag={self.tag!r}, minutes={self.minutes})>"
        )
