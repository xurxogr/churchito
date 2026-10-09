"""Tests for WarService."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.wars.exceptions import (
    NoActiveWarError,
    WarAlreadyActiveError,
    WarDateInFutureError,
    WarEndBeforeStartError,
    WarNumberNotHigherError,
)
from discord_bot.wars.service import WarService, war_name

GUILD = 123
OTHER_GUILD = 456
USER = 10
WARDEN = "Warden"


class TestStartWar:
    """Starting a war."""

    async def test_start_persists_the_war(self, test_session: AsyncSession) -> None:
        """A started war gets an id, a derived name, a start date and no end."""
        service = WarService(test_session)

        war, created = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER
        )

        assert created is True
        assert war.id is not None
        assert war.guild_id == GUILD
        assert war.name == war_name(120) == "War 120"
        assert war.number == 120
        assert war.faction == WARDEN
        assert war.started_by == USER
        assert war.started_at.tzinfo is not None
        assert war.ended_at is None
        assert war.is_active

    async def test_start_with_explicit_date(self, test_session: AsyncSession) -> None:
        """The start date can be given, e.g. for a war that began earlier."""
        service = WarService(test_session)
        started_at = datetime(2026, 10, 1, 18, 0, tzinfo=UTC)

        war, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER, started_at=started_at
        )

        assert war.started_at == started_at

    async def test_start_rejects_future_date(self, test_session: AsyncSession) -> None:
        """A war cannot start at an instant that has not happened yet."""
        service = WarService(test_session)
        future = datetime.now(UTC) + timedelta(days=1)

        with pytest.raises(WarDateInFutureError) as excinfo:
            await service.start_war(
                faction=WARDEN, guild_id=GUILD, number=120, started_by=USER, started_at=future
            )

        assert excinfo.value.date == future

    async def test_start_rejects_second_active_war(self, test_session: AsyncSession) -> None:
        """Only one active war per guild."""
        service = WarService(test_session)
        first, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER
        )

        with pytest.raises(WarAlreadyActiveError) as excinfo:
            await service.start_war(faction=WARDEN, guild_id=GUILD, number=121, started_by=USER)

        assert excinfo.value.war.id == first.id

    async def test_start_same_number_with_date_corrects_the_start(
        self, test_session: AsyncSession
    ) -> None:
        """Repeating the active number with a date moves its start instead of failing."""
        service = WarService(test_session)
        first, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER
        )
        corrected = datetime(2026, 10, 1, tzinfo=UTC)

        war, created = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER + 1, started_at=corrected
        )

        assert created is False
        assert war.id == first.id
        assert war.started_at == corrected
        assert war.started_by == USER
        assert len(await service.list_wars(guild_id=GUILD)) == 1

    async def test_correction_also_updates_the_faction(self, test_session: AsyncSession) -> None:
        """Starting the active war again fixes a wrongly chosen faction too."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)

        war, created = await service.start_war(
            faction="Colonial",
            guild_id=GUILD,
            number=120,
            started_by=USER,
            started_at=datetime(2026, 10, 1, tzinfo=UTC),
        )

        assert created is False
        assert war.faction == "Colonial"

    async def test_start_same_number_without_date_is_rejected(
        self, test_session: AsyncSession
    ) -> None:
        """Without a date there is nothing to correct, so the active war blocks it."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)

        with pytest.raises(WarAlreadyActiveError):
            await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)

    async def test_start_allowed_after_previous_ended(self, test_session: AsyncSession) -> None:
        """Once the active war ends another one can start."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)
        await service.end_war(guild_id=GUILD, ended_by=USER, winner_faction=WARDEN)

        war, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=121, started_by=USER
        )

        assert war.name == "War 121"

    async def test_start_allows_number_gaps(self, test_session: AsyncSession) -> None:
        """The number only has to be higher, not consecutive."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=60, started_by=USER)
        await service.end_war(guild_id=GUILD, ended_by=USER, winner_faction=WARDEN)

        war, _ = await service.start_war(faction=WARDEN, guild_id=GUILD, number=62, started_by=USER)

        assert war.number == 62

    @pytest.mark.parametrize("number", [59, 60])
    async def test_start_rejects_number_not_above_last(
        self, test_session: AsyncSession, number: int
    ) -> None:
        """A past or repeated number is refused once that war has ended."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=60, started_by=USER)
        await service.end_war(guild_id=GUILD, ended_by=USER, winner_faction=WARDEN)

        with pytest.raises(WarNumberNotHigherError) as excinfo:
            await service.start_war(faction=WARDEN, guild_id=GUILD, number=number, started_by=USER)

        assert (excinfo.value.number, excinfo.value.last_number) == (number, 60)

    async def test_start_is_scoped_per_guild(self, test_session: AsyncSession) -> None:
        """Another guild's wars neither block nor bound this one."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=OTHER_GUILD, number=200, started_by=USER)

        war, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER
        )

        assert war.guild_id == GUILD


class TestEndWar:
    """Ending a war."""

    async def test_end_sets_end_date_and_winner(self, test_session: AsyncSession) -> None:
        """Ending stamps the end date, who ended it and the winner."""
        service = WarService(test_session)
        await service.start_war(
            faction=WARDEN,
            guild_id=GUILD,
            number=120,
            started_by=USER,
            started_at=datetime.now(UTC) - timedelta(hours=1),
        )

        war = await service.end_war(guild_id=GUILD, ended_by=USER, winner_faction=WARDEN)

        assert war.ended_at is not None
        assert war.ended_at.tzinfo is not None
        assert war.ended_by == USER
        assert war.winner_faction == WARDEN
        assert not war.is_active

    async def test_end_with_explicit_date(self, test_session: AsyncSession) -> None:
        """The end date can be given."""
        service = WarService(test_session)
        await service.start_war(
            faction=WARDEN,
            guild_id=GUILD,
            number=120,
            started_by=USER,
            started_at=datetime(2026, 10, 1, tzinfo=UTC),
        )
        ended_at = datetime(2026, 10, 5, tzinfo=UTC)

        war = await service.end_war(
            guild_id=GUILD, ended_by=USER, winner_faction=WARDEN, ended_at=ended_at
        )

        assert war.ended_at == ended_at

    async def test_end_rejects_future_date(self, test_session: AsyncSession) -> None:
        """A war cannot end at an instant that has not happened yet."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)

        with pytest.raises(WarDateInFutureError):
            await service.end_war(
                guild_id=GUILD,
                ended_by=USER,
                winner_faction=WARDEN,
                ended_at=datetime.now(UTC) + timedelta(minutes=5),
            )

    @pytest.mark.parametrize(
        "ended_at", [datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 10, 5, tzinfo=UTC)]
    )
    async def test_end_rejects_date_not_after_start(
        self, test_session: AsyncSession, ended_at: datetime
    ) -> None:
        """A war cannot end before, or at the same instant, it started."""
        service = WarService(test_session)
        started, _ = await service.start_war(
            faction=WARDEN,
            guild_id=GUILD,
            number=120,
            started_by=USER,
            started_at=datetime(2026, 10, 5, tzinfo=UTC),
        )

        with pytest.raises(WarEndBeforeStartError) as excinfo:
            await service.end_war(
                guild_id=GUILD, ended_by=USER, winner_faction=WARDEN, ended_at=ended_at
            )

        assert excinfo.value.war.id == started.id
        assert excinfo.value.ended_at == ended_at
        assert started.is_active

    async def test_end_without_active_war_raises(self, test_session: AsyncSession) -> None:
        """Ending when nothing is active is an error."""
        service = WarService(test_session)

        with pytest.raises(NoActiveWarError):
            await service.end_war(guild_id=GUILD, ended_by=USER, winner_faction=WARDEN)


class TestQueries:
    """Read-side helpers."""

    async def test_get_active_war_none(self, test_session: AsyncSession) -> None:
        """No war means None."""
        service = WarService(test_session)

        assert await service.get_active_war(GUILD) is None

    async def test_get_active_war_ignores_ended_and_other_guilds(
        self, test_session: AsyncSession
    ) -> None:
        """Only this guild's open war is returned."""
        service = WarService(test_session)
        await service.start_war(
            faction=WARDEN,
            guild_id=GUILD,
            number=1,
            started_by=USER,
            started_at=datetime.now(UTC) - timedelta(days=1),
        )
        await service.end_war(guild_id=GUILD, ended_by=USER, winner_faction=WARDEN)
        await service.start_war(faction=WARDEN, guild_id=OTHER_GUILD, number=1, started_by=USER)
        current, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=2, started_by=USER
        )

        active = await service.get_active_war(GUILD)

        assert active is not None
        assert active.id == current.id

    async def test_get_last_war_number(self, test_session: AsyncSession) -> None:
        """The highest number of the guild, None without wars."""
        service = WarService(test_session)
        assert await service.get_last_war_number(GUILD) is None
        await service.start_war(faction=WARDEN, guild_id=OTHER_GUILD, number=999, started_by=USER)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)

        assert await service.get_last_war_number(GUILD) == 120

    async def test_get_by_id(self, test_session: AsyncSession) -> None:
        """Lookup by primary key."""
        service = WarService(test_session)
        war, _ = await service.start_war(
            faction=WARDEN, guild_id=GUILD, number=120, started_by=USER
        )

        assert (await service.get_by_id(war.id)) is not None
        assert await service.get_by_id(99999) is None

    async def test_list_wars_newest_first_with_limit(self, test_session: AsyncSession) -> None:
        """History lists this guild's wars by start date, newest first."""
        service = WarService(test_session)
        base = datetime(2026, 1, 1, tzinfo=UTC)
        for index in range(3):
            await service.start_war(
                faction=WARDEN,
                guild_id=GUILD,
                number=index + 1,
                started_by=USER,
                started_at=base + timedelta(days=index),
            )
            await service.end_war(
                guild_id=GUILD,
                ended_by=USER,
                winner_faction=WARDEN,
                ended_at=base + timedelta(days=index, hours=1),
            )
        await service.start_war(faction=WARDEN, guild_id=OTHER_GUILD, number=1, started_by=USER)

        wars = await service.list_wars(guild_id=GUILD, limit=2)

        assert [war.name for war in wars] == ["War 3", "War 2"]

    async def test_list_wars_default_limit(self, test_session: AsyncSession) -> None:
        """The default limit still returns every war of a small history."""
        service = WarService(test_session)
        await service.start_war(faction=WARDEN, guild_id=GUILD, number=120, started_by=USER)

        wars = await service.list_wars(guild_id=GUILD)

        assert len(wars) == 1
