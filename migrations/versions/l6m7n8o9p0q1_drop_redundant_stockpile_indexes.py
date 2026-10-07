"""Drop the redundant stockpile indexes.

Revision ID: l6m7n8o9p0q1
Revises: k5l6m7n8o9p0
Create Date: 2026-10-08 00:00:00.000000

ix_stockpile_guild_id is a prefix of ix_stockpile_hex_city and
ix_stockpile_location_name duplicates the uq_stockpile_location_name unique
constraint column for column, so both only cost write time and space.
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "l6m7n8o9p0q1"
down_revision: str | None = "k5l6m7n8o9p0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Drop the two indexes covered by other indexes."""
    op.drop_index("ix_stockpile_location_name", table_name="stockpiles")
    op.drop_index("ix_stockpile_guild_id", table_name="stockpiles")


def downgrade() -> None:
    """Recreate the dropped indexes."""
    op.create_index("ix_stockpile_guild_id", "stockpiles", ["guild_id"])
    op.create_index(
        "ix_stockpile_location_name",
        "stockpiles",
        ["guild_id", "hex_key", "city", "name"],
    )
