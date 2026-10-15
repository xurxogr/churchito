"""Define the activity tags that channels and role rules already use.

Revision ID: m7n8o9p0q1r2
Revises: 8a1c2d3e4f5b
Create Date: 2026-10-15 12:00:00.000000

Channels and role rules now pick a tag from a tags table instead of typing
it. Every tag already typed becomes a cumulative tag, which is how roles
were granted until now. Role rules without a tag counted every tracked
channel: they move to an ``all`` tag given to every channel already tracked,
so they keep counting the same channels.
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "m7n8o9p0q1r2"
down_revision: str | Sequence[str] | None = "8a1c2d3e4f5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COG = "activity"
ALL_TAG = "all"


def _load(value: str | None) -> list[dict[str, Any]]:
    """Parse a stored table, tolerating missing or malformed values.

    Args:
        value (str | None): JSON text from the database

    Returns:
        list[dict[str, Any]]: Table rows, empty when unusable
    """
    try:
        rows = json.loads(value) if value is not None else []
    except json.JSONDecodeError, TypeError:
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _tag(value: Any) -> str:
    """Normalize a tag like the activity cog does.

    Args:
        value (Any): Tag as stored

    Returns:
        str: Trimmed, lower-cased tag
    """
    return str(value or "").strip().lower()


def define_tags(
    *, channels: list[dict[str, Any]], rules: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Build the tags table from the tags in use and give untagged rules a tag.

    Args:
        channels (list[dict[str, Any]]): Tracked channel rows
        rules (list[dict[str, Any]]): Role rule rows

    Returns:
        tuple: (tags, tracked channels, role rules) to store
    """
    used: list[str] = []
    for row in [*channels, *rules]:
        tag = _tag(row.get("tag"))
        if tag and tag not in used:
            used.append(tag)
    untagged = any(not _tag(row.get("tag")) for row in rules)
    if not untagged:
        return [{"tag": tag, "mode": "cumulative"} for tag in used], channels, rules
    all_tag = ALL_TAG
    suffix = 2
    while all_tag in used:
        all_tag = f"{ALL_TAG}_{suffix}"
        suffix += 1
    tracked: list[Any] = []
    for row in channels:
        if row.get("channel") and row["channel"] not in tracked:
            tracked.append(row["channel"])
    return (
        [{"tag": tag, "mode": "cumulative"} for tag in [*used, all_tag]],
        [*channels, *({"channel": channel, "tag": all_tag} for channel in tracked)],
        [row if _tag(row.get("tag")) else {**row, "tag": all_tag} for row in rules],
    )


def _upsert(conn: sa.Connection, *, guild_id: int, key: str, value: Any, now: str) -> None:
    """Store one activity option of a guild.

    Args:
        conn (sa.Connection): Migration connection
        guild_id (int): Guild ID
        key (str): Option key
        value (Any): Value to store as JSON
        now (str): Timestamp for updated_at
    """
    conn.execute(
        sa.text("""
            INSERT INTO guild_configs (guild_id, cog_name, key, value, updated_at)
            VALUES (:guild_id, :cog, :key, :value, :updated_at)
            ON CONFLICT (guild_id, cog_name, key)
            DO UPDATE SET value = :value, updated_at = :updated_at
        """),
        {
            "guild_id": guild_id,
            "cog": COG,
            "key": key,
            "value": json.dumps(value),
            "updated_at": now,
        },
    )


def upgrade() -> None:
    """Define the tags of every guild that tracks channels or grants activity roles."""
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("""
            SELECT guild_id, key, value FROM guild_configs
            WHERE cog_name = :cog AND key IN ('tags', 'tracked_channels', 'role_rules')
        """),
        {"cog": COG},
    )
    by_guild: dict[int, dict[str, str | None]] = {}
    for guild_id, key, value in rows:
        by_guild.setdefault(guild_id, {})[key] = value
    now = datetime.now(UTC).isoformat()
    for guild_id, values in by_guild.items():
        if "tags" in values:
            continue
        tags, channels, rules = define_tags(
            channels=_load(values.get("tracked_channels")), rules=_load(values.get("role_rules"))
        )
        if not tags:
            continue
        _upsert(conn, guild_id=guild_id, key="tags", value=tags, now=now)
        _upsert(conn, guild_id=guild_id, key="tracked_channels", value=channels, now=now)
        _upsert(conn, guild_id=guild_id, key="role_rules", value=rules, now=now)


def downgrade() -> None:
    """Drop the tags table; channels and rules keep the tags they were given."""
    op.get_bind().execute(
        sa.text("DELETE FROM guild_configs WHERE cog_name = :cog AND key = 'tags'"),
        {"cog": COG},
    )
