"""Tests for the activity models."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import Table

from discord_bot.activity.models import VoiceSession, WarParticipant


def _indexes(table: Table) -> dict[str, tuple[str, ...]]:
    """Index name → column names for a table."""
    return {str(idx.name): tuple(col.name for col in idx.columns) for idx in table.indexes}


class TestWarParticipant:
    """Participant rows."""

    def test_repr(self) -> None:
        """The repr names the war and the user."""
        participant = WarParticipant(id=1, war_id=2, user_id=3, joined_at=datetime.now(UTC))

        assert repr(participant) == "<WarParticipant(id=1, war_id=2, user_id=3)>"

    def test_one_row_per_user_and_war(self) -> None:
        """A unique constraint backs the idempotent registration."""
        constraints = {c.name for c in WarParticipant.__table__.constraints}

        assert "uq_war_participant_war_user" in constraints


class TestVoiceSession:
    """Session rows."""

    def test_repr_and_is_open(self) -> None:
        """The repr names the user and tag; a session is open until ended_at is set."""
        started = datetime.now(UTC)
        session = VoiceSession(
            id=1,
            war_id=2,
            user_id=3,
            tag="front",
            channel_id=4,
            channel_name="Front",
            started_at=started,
        )

        assert repr(session) == "<VoiceSession(id=1, war_id=2, user_id=3, tag='front')>"
        assert session.is_open
        session.ended_at = started + timedelta(minutes=1)
        assert not session.is_open

    def test_indexes(self) -> None:
        """Totals read (war, user); flush and recovery read (war, ended_at)."""
        indexes = _indexes(VoiceSession.__table__)

        assert indexes["ix_voice_session_war_user"] == ("war_id", "user_id")
        assert indexes["ix_voice_session_war_ended"] == ("war_id", "ended_at")
