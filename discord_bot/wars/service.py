"""Service for war operations.

The service owns the "one active war per guild" rule and every read the
cog, the dashboard and the future internal API need. It works on a session
the caller provides and never touches Discord, so the same code serves a
slash command and an HTTP endpoint.

Concurrency note: the uniqueness check and the insert are two statements,
so two simultaneous starts for the same guild must be serialized by the
caller (the cog holds a per-guild lock around each call).
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.utils.time import ensure_utc
from discord_bot.wars.exceptions import NoActiveWarError, WarAlreadyActiveError
from discord_bot.wars.models import War

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_LIMIT = 20


class WarService:
    """Start, end and query the wars of a guild."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the war service.

        Args:
            session (AsyncSession): Database session
        """
        self._session = session

    async def get_active_war(self, guild_id: int) -> War | None:
        """The war currently open in a guild, if any.

        Args:
            guild_id (int): Guild ID

        Returns:
            War | None: The active war, or None when there is none
        """
        result = await self._session.execute(
            select(War).where(War.guild_id == guild_id, War.ended_at.is_(None))
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, war_id: int) -> War | None:
        """Look a war up by primary key.

        Args:
            war_id (int): War ID

        Returns:
            War | None: The war, or None if it does not exist
        """
        return await self._session.get(War, war_id)

    async def list_wars(
        self, *, guild_id: int, limit: int = DEFAULT_HISTORY_LIMIT
    ) -> Sequence[War]:
        """History of a guild, newest first.

        Args:
            guild_id (int): Guild ID
            limit (int): Maximum number of wars to return

        Returns:
            Sequence[War]: Wars ordered by start date, most recent first
        """
        result = await self._session.execute(
            select(War)
            .where(War.guild_id == guild_id)
            .order_by(War.started_at.desc(), War.id.desc())
            .limit(limit)
        )
        return result.scalars().all()

    async def start_war(
        self,
        *,
        guild_id: int,
        name: str,
        started_by: int,
        number: int | None = None,
        faction: str | None = None,
        started_at: datetime | None = None,
    ) -> War:
        """Open a new war in a guild.

        Args:
            guild_id (int): Guild ID
            name (str): Display name of the war
            started_by (int): Discord user ID of whoever started it
            number (int | None): Optional war number
            faction (str | None): Optional faction the guild plays for
            started_at (datetime | None): Start instant; defaults to now

        Returns:
            War: The persisted war

        Raises:
            WarAlreadyActiveError: If the guild already has an active war
        """
        active = await self.get_active_war(guild_id)
        if active is not None:
            raise WarAlreadyActiveError(active)

        war = War(
            guild_id=guild_id,
            name=name,
            number=number,
            faction=faction,
            started_by=started_by,
            started_at=started_at or datetime.now(UTC),
        )
        self._session.add(war)
        await self._session.flush()
        logger.info(f"[{guild_id}] War started: {name!r} (ID: {war.id}) by {started_by}")
        return war

    async def end_war(
        self,
        *,
        guild_id: int,
        ended_by: int,
        winner_faction: str | None = None,
        ended_at: datetime | None = None,
    ) -> War:
        """Close the active war of a guild.

        Args:
            guild_id (int): Guild ID
            ended_by (int): Discord user ID of whoever ended it
            winner_faction (str | None): Optional winning faction
            ended_at (datetime | None): End instant; defaults to now

        Returns:
            War: The updated war

        Raises:
            NoActiveWarError: If the guild has no active war
            ValueError: If the end instant is before the start
        """
        war = await self.get_active_war(guild_id)
        if war is None:
            raise NoActiveWarError(guild_id)

        end = ended_at or datetime.now(UTC)
        started_at = ensure_utc(war.started_at)
        if end < started_at:
            raise ValueError(f"War cannot end ({end}) before it started ({started_at})")

        war.ended_at = end
        war.ended_by = ended_by
        war.winner_faction = winner_faction
        await self._session.flush()
        logger.info(f"[{guild_id}] War ended: {war.name!r} (ID: {war.id}) by {ended_by}")
        return war
