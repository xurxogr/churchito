"""Tests for the War model's derived state."""

from datetime import UTC, datetime, timedelta

from discord_bot.wars.enums import WarResult, WarStatus
from discord_bot.wars.models import War

NOW = datetime(2026, 10, 9, 12, 0, tzinfo=UTC)


def _war(**overrides: object) -> War:
    """Build a war with sensible defaults.

    Args:
        **overrides (object): Column values to override.

    Returns:
        War: The war instance (not persisted).
    """
    values: dict[str, object] = {
        "guild_id": 1,
        "name": "War 120",
        "started_by": 10,
        "started_at": NOW - timedelta(days=1),
    }
    values.update(overrides)
    return War(**values)


class TestWarStatus:
    """Status derives from the dates, it is never stored."""

    def test_pending_before_start(self) -> None:
        """A war whose start is in the future is pending."""
        war = _war(started_at=NOW + timedelta(hours=1))

        assert war.status_at(NOW) == WarStatus.PENDING

    def test_active_between_start_and_end(self) -> None:
        """A started war without an end date is active."""
        war = _war()

        assert war.status_at(NOW) == WarStatus.ACTIVE
        assert war.is_active

    def test_ended_once_ended_at_is_set(self) -> None:
        """A war with an end date is ended."""
        war = _war(ended_at=NOW - timedelta(hours=1))

        assert war.status_at(NOW) == WarStatus.ENDED
        assert not war.is_active


class TestWarResult:
    """Result derives from the factions, it is never stored."""

    def test_unknown_without_winner(self) -> None:
        """No winner recorded means no result."""
        war = _war(faction="colonial")

        assert war.result == WarResult.UNKNOWN

    def test_unknown_without_own_faction(self) -> None:
        """A winner without knowing our side gives no result."""
        war = _war(winner_faction="colonial")

        assert war.result == WarResult.UNKNOWN

    def test_victory_when_winner_matches_faction(self) -> None:
        """Our faction winning is a victory, case-insensitively."""
        war = _war(faction="Colonial", winner_faction="colonial")

        assert war.result == WarResult.VICTORY

    def test_defeat_when_winner_differs(self) -> None:
        """Another faction winning is a defeat."""
        war = _war(faction="colonial", winner_faction="warden")

        assert war.result == WarResult.DEFEAT


class TestWarDuration:
    """Duration is measured up to the end, or up to now while active."""

    def test_duration_of_ended_war(self) -> None:
        """Ended wars measure start to end."""
        war = _war(started_at=NOW - timedelta(days=2), ended_at=NOW - timedelta(days=1))

        assert war.duration_at(NOW) == timedelta(days=1)

    def test_duration_of_active_war(self) -> None:
        """Active wars measure start to now."""
        war = _war(started_at=NOW - timedelta(hours=6))

        assert war.duration_at(NOW) == timedelta(hours=6)

    def test_duration_of_pending_war_is_zero(self) -> None:
        """A war that has not started yet has no duration."""
        war = _war(started_at=NOW + timedelta(hours=1))

        assert war.duration_at(NOW) == timedelta(0)


class TestNaiveDatetimes:
    """SQLite hands back naive datetimes; they are read as UTC."""

    def test_status_with_naive_start(self) -> None:
        """A naive start compares against an aware now without raising."""
        war = _war(started_at=datetime(2026, 10, 9, 11, 0))

        assert war.status_at(NOW) == WarStatus.ACTIVE

    def test_duration_with_naive_dates(self) -> None:
        """Naive start and end still measure the right span."""
        war = _war(started_at=datetime(2026, 10, 8, 12, 0), ended_at=datetime(2026, 10, 9, 12, 0))

        assert war.duration_at(NOW) == timedelta(days=1)


def test_repr_mentions_identity() -> None:
    """The repr is useful in logs."""
    war = _war(id=7)

    assert "7" in repr(war)
    assert "War 120" in repr(war)
