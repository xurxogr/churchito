"""Database access for war participants, voice sessions and text credits."""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.activity.models import TextCredit, VoiceSession, WarParticipant
from discord_bot.common.utils.time import ensure_utc

SECONDS_PER_MINUTE = 60


def _minutes_between(*, start: datetime, end: datetime) -> int:
    """Whole minutes from start to end, rounded, never negative.

    Args:
        start (datetime): Session start
        end (datetime): Reference instant

    Returns:
        int: Rounded minutes, 0 when end precedes start
    """
    elapsed = max(ensure_utc(end) - ensure_utc(start), timedelta(0))
    return round(elapsed.total_seconds() / SECONDS_PER_MINUTE)


class ActivityService:
    """Reads and writes participants, sessions and credits; the caller owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        """Initialize the service.

        Args:
            session (AsyncSession): Database session
        """
        self.session = session

    async def register_participant(
        self, *, war_id: int, user_id: int, now: datetime
    ) -> WarParticipant:
        """Record a member as participant of a war, keeping the first sighting.

        Args:
            war_id (int): War
            user_id (int): Discord user ID
            now (datetime): Instant of the sighting

        Returns:
            WarParticipant: Existing or new participant row
        """
        existing = await self.session.scalar(
            select(WarParticipant).where(
                WarParticipant.war_id == war_id, WarParticipant.user_id == user_id
            )
        )
        if existing is not None:
            return existing
        participant = WarParticipant(war_id=war_id, user_id=user_id, joined_at=now)
        self.session.add(participant)
        await self.session.flush()
        return participant

    async def list_participants(self, war_id: int) -> list[WarParticipant]:
        """Participants of a war in join order.

        Args:
            war_id (int): War

        Returns:
            list[WarParticipant]: Participants
        """
        result = await self.session.scalars(
            select(WarParticipant)
            .where(WarParticipant.war_id == war_id)
            .order_by(WarParticipant.joined_at, WarParticipant.id)
        )
        return list(result)

    async def open_session(
        self,
        *,
        war_id: int,
        user_id: int,
        tag: str,
        channel_id: int,
        channel_name: str,
        started_at: datetime,
    ) -> VoiceSession:
        """Start counting a member in a tracked channel.

        Args:
            war_id (int): War
            user_id (int): Discord user ID
            tag (str): Tag of the channel in the guild config
            channel_id (int): Voice channel ID
            channel_name (str): Voice channel name at the time
            started_at (datetime): Session start

        Returns:
            VoiceSession: The open session
        """
        voice_session = VoiceSession(
            war_id=war_id,
            user_id=user_id,
            tag=tag,
            channel_id=channel_id,
            channel_name=channel_name,
            started_at=started_at,
            duration_minutes=0,
        )
        self.session.add(voice_session)
        await self.session.flush()
        return voice_session

    async def close_session(self, *, session_id: int, ended_at: datetime) -> VoiceSession | None:
        """Stop counting a session and fix its final duration.

        Args:
            session_id (int): Session to close
            ended_at (datetime): Session end

        Returns:
            VoiceSession | None: The closed session, or None if unknown or already closed
        """
        voice_session = await self.session.get(VoiceSession, session_id)
        if voice_session is None or not voice_session.is_open:
            return None
        voice_session.ended_at = ended_at
        voice_session.duration_minutes = _minutes_between(
            start=voice_session.started_at, end=ended_at
        )
        await self.session.flush()
        return voice_session

    async def get_open_sessions(self, war_id: int) -> list[VoiceSession]:
        """Sessions of a war that are still being counted.

        Args:
            war_id (int): War

        Returns:
            list[VoiceSession]: Open sessions
        """
        result = await self.session.scalars(
            select(VoiceSession)
            .where(VoiceSession.war_id == war_id, VoiceSession.ended_at.is_(None))
            .order_by(VoiceSession.id)
        )
        return list(result)

    async def list_sessions(self, war_id: int) -> list[VoiceSession]:
        """All sessions of a war.

        Args:
            war_id (int): War

        Returns:
            list[VoiceSession]: Sessions in creation order
        """
        result = await self.session.scalars(
            select(VoiceSession).where(VoiceSession.war_id == war_id).order_by(VoiceSession.id)
        )
        return list(result)

    async def flush_open_sessions(self, *, war_id: int, now: datetime) -> int:
        """Refresh the running duration of the open sessions of a war.

        Args:
            war_id (int): War
            now (datetime): Reference instant

        Returns:
            int: Number of sessions refreshed
        """
        open_sessions = await self.get_open_sessions(war_id)
        for voice_session in open_sessions:
            voice_session.duration_minutes = _minutes_between(
                start=voice_session.started_at, end=now
            )
        await self.session.flush()
        return len(open_sessions)

    async def close_open_sessions(self, *, war_id: int, ended_at: datetime) -> int:
        """Close every open session of a war (the war ended).

        Args:
            war_id (int): War
            ended_at (datetime): Session end

        Returns:
            int: Number of sessions closed
        """
        open_sessions = await self.get_open_sessions(war_id)
        for voice_session in open_sessions:
            voice_session.ended_at = ended_at
            voice_session.duration_minutes = _minutes_between(
                start=voice_session.started_at, end=ended_at
            )
        await self.session.flush()
        return len(open_sessions)

    async def close_all_open_sessions(self, ended_at: datetime) -> int:
        """Close every open session of every war (the bot is shutting down).

        Args:
            ended_at (datetime): Session end

        Returns:
            int: Number of sessions closed
        """
        result = await self.session.scalars(
            select(VoiceSession).where(VoiceSession.ended_at.is_(None))
        )
        open_sessions = list(result)
        for voice_session in open_sessions:
            voice_session.ended_at = ended_at
            voice_session.duration_minutes = _minutes_between(
                start=voice_session.started_at, end=ended_at
            )
        await self.session.flush()
        return len(open_sessions)

    async def close_stale_sessions(self) -> int:
        """Close sessions left open by an unclean shutdown.

        Nothing is known past the last flush, so each session ends at its
        start plus the minutes already recorded.

        Returns:
            int: Number of sessions closed
        """
        result = await self.session.scalars(
            select(VoiceSession).where(VoiceSession.ended_at.is_(None))
        )
        stale = list(result)
        for voice_session in stale:
            voice_session.ended_at = ensure_utc(voice_session.started_at) + timedelta(
                minutes=voice_session.duration_minutes
            )
        await self.session.flush()
        return len(stale)

    async def add_text_credit(
        self,
        *,
        war_id: int,
        user_id: int,
        tag: str,
        channel_id: int,
        minutes: int,
        credited_at: datetime,
    ) -> TextCredit:
        """Record the minutes a message in a tracked text channel is worth.

        Args:
            war_id (int): Active war
            user_id (int): Member who wrote
            tag (str): Tag the channel counts under
            channel_id (int): Text channel (the parent channel for threads)
            minutes (int): Minutes credited
            credited_at (datetime): Instant of the message

        Returns:
            TextCredit: The stored credit
        """
        credit = TextCredit(
            war_id=war_id,
            user_id=user_id,
            tag=tag,
            channel_id=channel_id,
            minutes=minutes,
            credited_at=credited_at,
        )
        self.session.add(credit)
        await self.session.flush()
        return credit

    async def minutes_by_user(self, *, war_id: int, tag: str | None = None) -> dict[int, int]:
        """Total counted minutes per member in a war, voice and text together.

        Args:
            war_id (int): War
            tag (str | None): Only minutes of this tag, or every tag

        Returns:
            dict[int, int]: User ID to minutes; members without any are absent
        """
        voice = (
            select(VoiceSession.user_id, func.sum(VoiceSession.duration_minutes))
            .where(VoiceSession.war_id == war_id)
            .group_by(VoiceSession.user_id)
        )
        text = (
            select(TextCredit.user_id, func.sum(TextCredit.minutes))
            .where(TextCredit.war_id == war_id)
            .group_by(TextCredit.user_id)
        )
        if tag is not None:
            voice = voice.where(VoiceSession.tag == tag)
            text = text.where(TextCredit.tag == tag)
        totals: dict[int, int] = {}
        for query in (voice, text):
            for user_id, minutes in (await self.session.execute(query)).all():
                totals[int(user_id)] = totals.get(int(user_id), 0) + int(minutes)
        return totals
