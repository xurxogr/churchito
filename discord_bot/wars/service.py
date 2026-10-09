"""Service for war operations.

The service owns the rules of a guild's war history and every read the cog,
the dashboard and the future internal API need:

* one active war per guild (started, not ended);
* war numbers only go up, gaps allowed;
* no instant in the future, and a war ends strictly after it started;
* starting the active war again with a date corrects its start.

It works on a session the caller provides and never touches Discord, so the
same code serves a slash command and an HTTP endpoint.

Concurrency note: the checks and the write are separate statements, so two
simultaneous starts for the same guild must be serialized by the caller (the
cog holds a per-guild lock around each call).
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.utils.time import ensure_utc
from discord_bot.wars.exceptions import (
    NoActiveWarError,
    WarAlreadyActiveError,
    WarDateInFutureError,
    WarEndBeforeStartError,
    WarNumberNotHigherError,
)
from discord_bot.wars.models import War

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_LIMIT = 20
WAR_NAME_TEMPLATE = "War {number}"


class WarStart(NamedTuple):
    """Outcome of ``start_war``: the war and whether it was just created."""

    war: War
    created: bool


def war_name(number: int) -> str:
    """Display name of a war from its number.

    Args:
        number (int): Official war number

    Returns:
        str: The name, e.g. ``War 120``
    """
    return WAR_NAME_TEMPLATE.format(number=number)


def _reject_future(instant: datetime, now: datetime) -> None:
    """Refuse an instant that has not happened yet.

    Args:
        instant (datetime): Start or end instant to check
        now (datetime): Current instant

    Raises:
        WarDateInFutureError: If ``instant`` is after ``now``
    """
    if instant > now:
        raise WarDateInFutureError(instant)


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

    async def get_last_war_number(self, guild_id: int) -> int | None:
        """Highest war number recorded in a guild, active or ended.

        Args:
            guild_id (int): Guild ID

        Returns:
            int | None: The number, or None when the guild has no wars yet
        """
        result = await self._session.execute(
            select(func.max(War.number)).where(War.guild_id == guild_id)
        )
        value = result.scalar_one_or_none()
        return int(value) if value is not None else None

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
        number: int,
        faction: str,
        started_by: int,
        started_at: datetime | None = None,
    ) -> WarStart:
        """Open a new war in a guild, or correct the start of the active one.

        Starting the number of the active war again with an explicit date
        moves its start to that date, and sets its faction, instead of failing.

        Args:
            guild_id (int): Guild ID
            number (int): Official war number, above every war recorded so far
            faction (str): Faction the guild plays in this war
            started_by (int): Discord user ID of whoever started it
            started_at (datetime | None): Start instant; defaults to now

        Returns:
            WarStart: The war and whether it was created (False on a correction)

        Raises:
            WarDateInFutureError: If the start instant has not happened yet
            WarAlreadyActiveError: If another war is active in the guild
            WarNumberNotHigherError: If the number is not above the last recorded war
        """
        now = datetime.now(UTC)
        start = started_at or now
        _reject_future(instant=start, now=now)

        active = await self.get_active_war(guild_id)
        if active is not None:
            if active.number == number and started_at is not None:
                active.started_at = start
                active.faction = faction
                await self._session.flush()
                logger.info(f"[{guild_id}] War {number} start moved to {start} by {started_by}")
                return WarStart(war=active, created=False)
            raise WarAlreadyActiveError(active)

        last_number = await self.get_last_war_number(guild_id)
        if last_number is not None and number <= last_number:
            raise WarNumberNotHigherError(number=number, last_number=last_number)

        war = War(
            guild_id=guild_id,
            name=war_name(number),
            number=number,
            faction=faction,
            started_by=started_by,
            started_at=start,
        )
        self._session.add(war)
        await self._session.flush()
        logger.info(f"[{guild_id}] War {number} started (ID: {war.id}) by {started_by}")
        return WarStart(war=war, created=True)

    async def end_war(
        self,
        *,
        guild_id: int,
        ended_by: int,
        winner_faction: str,
        ended_at: datetime | None = None,
    ) -> War:
        """Close the active war of a guild.

        Args:
            guild_id (int): Guild ID
            ended_by (int): Discord user ID of whoever ended it
            winner_faction (str): Faction that won the war
            ended_at (datetime | None): End instant; defaults to now

        Returns:
            War: The updated war

        Raises:
            WarDateInFutureError: If the end instant has not happened yet
            NoActiveWarError: If the guild has no active war
            WarEndBeforeStartError: If the end instant is not after the start
        """
        now = datetime.now(UTC)
        end = ended_at or now
        _reject_future(instant=end, now=now)

        war = await self.get_active_war(guild_id)
        if war is None:
            raise NoActiveWarError(guild_id)
        if end <= ensure_utc(war.started_at):
            raise WarEndBeforeStartError(war=war, ended_at=end)

        war.ended_at = end
        war.ended_by = ended_by
        war.winner_faction = winner_faction
        await self._session.flush()
        logger.info(f"[{guild_id}] War ended: {war.name!r} (ID: {war.id}) by {ended_by}")
        return war
