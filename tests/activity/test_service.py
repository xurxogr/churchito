"""Tests for ActivityService."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.activity.service import ActivityService
from discord_bot.common.utils.time import ensure_utc
from discord_bot.wars.service import WarService

GUILD = 123
USER = 10
OTHER_USER = 11
FRONT = "front"
LOGI = "logistics"
CHANNEL = 555
T0 = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)


async def _war(session: AsyncSession, *, guild_id: int = GUILD, number: int = 120) -> int:
    """Start a war and return its id."""
    war, _ = await WarService(session).start_war(
        guild_id=guild_id,
        number=number,
        faction="Warden",
        started_by=USER,
        started_at=T0 - timedelta(days=1),
    )
    return war.id


async def _open(
    service: ActivityService,
    war_id: int,
    *,
    user_id: int = USER,
    tag: str = FRONT,
    started_at: datetime = T0,
) -> int:
    """Open a session with defaults and return its id."""
    session = await service.open_session(
        war_id=war_id,
        user_id=user_id,
        tag=tag,
        channel_id=CHANNEL,
        channel_name="Front line",
        started_at=started_at,
    )
    return session.id


class TestParticipants:
    """Registering who took part in a war."""

    async def test_register_participant_stores_first_join(self, test_session: AsyncSession) -> None:
        """The first join is kept; later joins do not move it."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)

        first = await service.register_participant(war_id=war_id, user_id=USER, now=T0)
        again = await service.register_participant(
            war_id=war_id, user_id=USER, now=T0 + timedelta(hours=2)
        )

        assert first.id == again.id
        assert again.joined_at == T0
        assert [p.user_id for p in await service.list_participants(war_id)] == [USER]

    async def test_participants_are_per_war(self, test_session: AsyncSession) -> None:
        """The same user is a separate participant in each war."""
        war_a = await _war(test_session)
        war_b = await _war(test_session, guild_id=456)
        service = ActivityService(test_session)

        await service.register_participant(war_id=war_a, user_id=USER, now=T0)
        await service.register_participant(war_id=war_b, user_id=USER, now=T0)
        await service.register_participant(war_id=war_b, user_id=OTHER_USER, now=T0)

        assert len(await service.list_participants(war_a)) == 1
        assert len(await service.list_participants(war_b)) == 2


class TestSessions:
    """Opening, closing and flushing voice sessions."""

    async def test_open_session(self, test_session: AsyncSession) -> None:
        """A new session is open with zero minutes."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)

        session = await service.open_session(
            war_id=war_id,
            user_id=USER,
            tag=FRONT,
            channel_id=CHANNEL,
            channel_name="Front line",
            started_at=T0,
        )

        assert session.id is not None
        assert (session.war_id, session.user_id, session.tag) == (war_id, USER, FRONT)
        assert (session.channel_id, session.channel_name) == (CHANNEL, "Front line")
        assert session.started_at == T0
        assert session.ended_at is None
        assert session.duration_minutes == 0
        assert session.is_open

    async def test_close_session_sets_end_and_rounded_minutes(
        self, test_session: AsyncSession
    ) -> None:
        """Closing stamps the end and the duration in whole minutes."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)
        session_id = await _open(service, war_id)

        closed = await service.close_session(
            session_id=session_id, ended_at=T0 + timedelta(minutes=90, seconds=40)
        )

        assert closed is not None
        assert closed.ended_at == T0 + timedelta(minutes=90, seconds=40)
        assert closed.duration_minutes == 91
        assert not closed.is_open

    async def test_close_session_never_goes_negative(self, test_session: AsyncSession) -> None:
        """A clock that went backwards yields zero minutes, not a negative duration."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)
        session_id = await _open(service, war_id)

        closed = await service.close_session(
            session_id=session_id, ended_at=T0 - timedelta(minutes=5)
        )

        assert closed is not None
        assert closed.duration_minutes == 0

    async def test_close_session_unknown_or_already_closed(
        self, test_session: AsyncSession
    ) -> None:
        """Closing a missing or closed session returns None and changes nothing."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)
        session_id = await _open(service, war_id)
        await service.close_session(session_id=session_id, ended_at=T0 + timedelta(minutes=10))

        assert await service.close_session(session_id=99999, ended_at=T0) is None
        again = await service.close_session(session_id=session_id, ended_at=T0 + timedelta(hours=5))

        assert again is None
        (session,) = await service.list_sessions(war_id)
        assert session.duration_minutes == 10

    async def test_flush_open_sessions_updates_only_open_ones(
        self, test_session: AsyncSession
    ) -> None:
        """The periodic flush refreshes the minutes of the open sessions of a war."""
        war_id = await _war(test_session)
        other_war = await _war(test_session, guild_id=456)
        service = ActivityService(test_session)
        open_id = await _open(service, war_id)
        closed_id = await _open(service, war_id, user_id=OTHER_USER)
        await service.close_session(session_id=closed_id, ended_at=T0 + timedelta(minutes=5))
        other_id = await _open(service, other_war)

        flushed = await service.flush_open_sessions(war_id=war_id, now=T0 + timedelta(hours=1))

        assert flushed == 1
        by_id = {s.id: s for s in await service.list_sessions(war_id)}
        assert by_id[open_id].duration_minutes == 60
        assert by_id[open_id].is_open
        assert by_id[closed_id].duration_minutes == 5
        (other,) = await service.list_sessions(other_war)
        assert other.id == other_id
        assert other.duration_minutes == 0

    async def test_close_open_sessions_of_a_war(self, test_session: AsyncSession) -> None:
        """Ending a war closes every open session of that war only."""
        war_id = await _war(test_session)
        other_war = await _war(test_session, guild_id=456)
        service = ActivityService(test_session)
        await _open(service, war_id)
        await _open(service, war_id, user_id=OTHER_USER, tag=LOGI)
        await _open(service, other_war)

        closed = await service.close_open_sessions(war_id=war_id, ended_at=T0 + timedelta(hours=2))

        assert closed == 2
        assert all(not s.is_open for s in await service.list_sessions(war_id))
        assert all(s.duration_minutes == 120 for s in await service.list_sessions(war_id))
        assert (await service.get_open_sessions(other_war))[0].is_open

    async def test_close_all_open_sessions(self, test_session: AsyncSession) -> None:
        """Shutting the bot down closes the open sessions of every war."""
        war_id = await _war(test_session)
        other_war = await _war(test_session, guild_id=456)
        service = ActivityService(test_session)
        await _open(service, war_id)
        await _open(service, other_war, started_at=T0 - timedelta(minutes=30))

        closed = await service.close_all_open_sessions(ended_at=T0 + timedelta(minutes=30))

        assert closed == 2
        assert await service.get_open_sessions(war_id) == []
        (other,) = await service.list_sessions(other_war)
        assert other.duration_minutes == 60

    async def test_close_stale_sessions_keeps_flushed_minutes(
        self, test_session: AsyncSession
    ) -> None:
        """Sessions left open by a crash end at their last flushed minute."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)
        session_id = await _open(service, war_id)
        await service.flush_open_sessions(war_id=war_id, now=T0 + timedelta(minutes=45))
        fresh_id = await _open(service, war_id, user_id=OTHER_USER)

        closed = await service.close_stale_sessions()

        assert closed == 2
        by_id = {s.id: s for s in await service.list_sessions(war_id)}
        assert ensure_utc(by_id[session_id].ended_at) == T0 + timedelta(minutes=45)
        assert by_id[session_id].duration_minutes == 45
        assert ensure_utc(by_id[fresh_id].ended_at) == T0
        assert by_id[fresh_id].duration_minutes == 0


class TestTotals:
    """Minutes per participant."""

    async def test_minutes_by_user_sums_sessions(self, test_session: AsyncSession) -> None:
        """All sessions of a user add up, open ones with their flushed minutes."""
        war_id = await _war(test_session)
        other_war = await _war(test_session, guild_id=456)
        service = ActivityService(test_session)
        first = await _open(service, war_id)
        await service.close_session(session_id=first, ended_at=T0 + timedelta(minutes=30))
        second = await _open(service, war_id, tag=LOGI, started_at=T0 + timedelta(hours=1))
        await service.close_session(session_id=second, ended_at=T0 + timedelta(hours=1, minutes=15))
        await _open(service, war_id, user_id=OTHER_USER)
        await service.flush_open_sessions(war_id=war_id, now=T0 + timedelta(minutes=20))
        unrelated = await _open(service, other_war)
        await service.close_session(session_id=unrelated, ended_at=T0 + timedelta(hours=9))

        assert await service.minutes_by_user(war_id=war_id) == {USER: 45, OTHER_USER: 20}

    async def test_minutes_by_user_filtered_by_tag(self, test_session: AsyncSession) -> None:
        """Only the sessions of the given tag count."""
        war_id = await _war(test_session)
        service = ActivityService(test_session)
        first = await _open(service, war_id)
        await service.close_session(session_id=first, ended_at=T0 + timedelta(minutes=30))
        second = await _open(service, war_id, tag=LOGI, started_at=T0 + timedelta(hours=1))
        await service.close_session(session_id=second, ended_at=T0 + timedelta(hours=1, minutes=15))

        assert await service.minutes_by_user(war_id=war_id, tag=LOGI) == {USER: 15}
        assert await service.minutes_by_user(war_id=war_id, tag="unused") == {}

    async def test_text_credits_add_to_voice_minutes(self, test_session: AsyncSession) -> None:
        """Credits count with the sessions, per tag and only for their war."""
        war_id = await _war(test_session)
        other_war = await _war(test_session, guild_id=456)
        service = ActivityService(test_session)
        voice = await _open(service, war_id)
        await service.close_session(session_id=voice, ended_at=T0 + timedelta(minutes=30))
        for user, tag, war in [
            (USER, FRONT, war_id),
            (USER, LOGI, war_id),
            (OTHER_USER, LOGI, war_id),
            (USER, FRONT, other_war),
        ]:
            credit = await service.add_text_credit(
                war_id=war, user_id=user, tag=tag, channel_id=9, minutes=5, credited_at=T0
            )
            assert credit.minutes == 5
            assert "minutes=5" in repr(credit)

        assert await service.minutes_by_user(war_id=war_id) == {USER: 40, OTHER_USER: 5}
        assert await service.minutes_by_user(war_id=war_id, tag=FRONT) == {USER: 35}
        assert await service.minutes_by_user(war_id=war_id, tag=LOGI) == {USER: 5, OTHER_USER: 5}

    async def test_minutes_by_user_empty_war(self, test_session: AsyncSession) -> None:
        """A war without sessions has no totals."""
        war_id = await _war(test_session)

        assert await ActivityService(test_session).minutes_by_user(war_id=war_id) == {}
