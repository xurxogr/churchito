"""Model for storing guild configuration values."""

from datetime import UTC, datetime
from typing import Any, override

from sqlalchemy import JSON, BigInteger, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from discord_bot.common.models import Base


class GuildConfig(Base):
    """Model for storing configuration values per guild and cog.

    This model stores configuration values set by each guild
    for each bot cog.
    """

    __tablename__ = "guild_configs"
    # The unique constraint's index also serves the (guild_id) and
    # (guild_id, cog_name) lookups, so no extra single-column indexes.
    __table_args__ = (UniqueConstraint("guild_id", "cog_name", "key", name="uq_guild_cog_key"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cog_name: Mapped[str] = mapped_column(String(100), nullable=False)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    @override
    def __repr__(self) -> str:
        """String representation.

        Returns:
            str: String representation of the configuration
        """
        return f"<GuildConfig(guild_id={self.guild_id}, cog={self.cog_name!r}, key={self.key!r})>"
