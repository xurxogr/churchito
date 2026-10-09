"""Add wars table.

Revision ID: 759fbd11fc4b
Revises: l6m7n8o9p0q1
Create Date: 2026-10-09 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "759fbd11fc4b"
down_revision: str | Sequence[str] | None = "l6m7n8o9p0q1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "wars",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("guild_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("faction", sa.String(length=50), nullable=True),
        sa.Column("winner_faction", sa.String(length=50), nullable=True),
        sa.Column("started_by", sa.BigInteger(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_by", sa.BigInteger(), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("wars", schema=None) as batch_op:
        batch_op.create_index("ix_war_guild_ended", ["guild_id", "ended_at"], unique=False)
        batch_op.create_index("ix_war_guild_started", ["guild_id", "started_at"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("wars", schema=None) as batch_op:
        batch_op.drop_index("ix_war_guild_started")
        batch_op.drop_index("ix_war_guild_ended")

    op.drop_table("wars")
