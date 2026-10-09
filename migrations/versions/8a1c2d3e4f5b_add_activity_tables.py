"""Add war_participants and voice_sessions tables.

Revision ID: 8a1c2d3e4f5b
Revises: 759fbd11fc4b
Create Date: 2026-10-09 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8a1c2d3e4f5b"
down_revision: str | Sequence[str] | None = "759fbd11fc4b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "war_participants",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("war_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["war_id"], ["wars.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("war_id", "user_id", name="uq_war_participant_war_user"),
    )
    with op.batch_alter_table("war_participants", schema=None) as batch_op:
        batch_op.create_index("ix_war_participants_war_id", ["war_id"], unique=False)

    op.create_table(
        "voice_sessions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("war_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("tag", sa.String(length=50), nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("channel_name", sa.String(length=100), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["war_id"], ["wars.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("voice_sessions", schema=None) as batch_op:
        batch_op.create_index("ix_voice_session_war_user", ["war_id", "user_id"], unique=False)
        batch_op.create_index("ix_voice_session_war_ended", ["war_id", "ended_at"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("voice_sessions", schema=None) as batch_op:
        batch_op.drop_index("ix_voice_session_war_ended")
        batch_op.drop_index("ix_voice_session_war_user")
    op.drop_table("voice_sessions")

    with op.batch_alter_table("war_participants", schema=None) as batch_op:
        batch_op.drop_index("ix_war_participants_war_id")
    op.drop_table("war_participants")
