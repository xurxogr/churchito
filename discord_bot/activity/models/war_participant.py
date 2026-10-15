"""Model for war participants.

A participant is a member seen in a tracked voice channel (muted or not),
or writing in a tracked text channel, at least once during a war. The row
is created on the first sighting and never updated afterwards.
"""

from datetime import datetime
from typing import override

from sqlalchemy import BigInteger, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from discord_bot.common.models import Base


class WarParticipant(Base):
    """A member who took part in a war."""

    __tablename__ = "war_participants"
    __table_args__ = (UniqueConstraint("war_id", "user_id", name="uq_war_participant_war_user"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    war_id: Mapped[int] = mapped_column(
        ForeignKey("wars.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    @override
    def __repr__(self) -> str:
        """String representation.

        Returns:
            str: String representation of the participant
        """
        return f"<WarParticipant(id={self.id}, war_id={self.war_id}, user_id={self.user_id})>"
