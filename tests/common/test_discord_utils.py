"""Tests for role helpers in discord_bot.common.utils.discord."""

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import discord

from discord_bot.common.utils import (
    delete_message,
    find_unassignable_roles,
    has_any_of_roles,
    has_any_role,
    utc_timestamp,
)


@contextmanager
def _forced_timezone(name: str) -> Iterator[None]:
    """Temporarily switch the process timezone, restoring it afterwards.

    Args:
        name (str): TZ database name, e.g. "America/New_York".
    """
    old_tz = os.environ.get("TZ")
    os.environ["TZ"] = name
    time.tzset()
    try:
        yield
    finally:
        if old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old_tz
        time.tzset()


class TestUtcTimestamp:
    """Tests for utc_timestamp."""

    def test_naive_datetime_is_treated_as_utc(self) -> None:
        """A naive datetime (as SQLite returns them) must be read as UTC, not local time."""
        aware = datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC)
        naive = aware.replace(tzinfo=None)

        with _forced_timezone("America/New_York"):
            assert utc_timestamp(naive) == int(aware.timestamp())

    def test_aware_datetime_is_unchanged(self) -> None:
        """A timezone-aware datetime keeps its own instant regardless of host timezone."""
        aware = datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC)

        with _forced_timezone("America/New_York"):
            assert utc_timestamp(aware) == int(aware.timestamp())


def _member_with_roles(*role_ids: int) -> MagicMock:
    """Build a member mock holding the given role IDs.

    Args:
        *role_ids (int): Role IDs the member has.

    Returns:
        MagicMock: Member mock with ``roles`` populated.
    """
    member = MagicMock(spec=discord.Member)
    roles = []
    for role_id in role_ids:
        role = MagicMock(spec=discord.Role)
        role.id = role_id
        roles.append(role)
    member.roles = roles
    return member


class TestHasAnyOfRoles:
    """has_any_of_roles: strict role membership, no permission fallback."""

    def test_true_when_member_holds_one_of_the_roles(self) -> None:
        """A single overlapping role is enough."""
        member = _member_with_roles(100, 200)

        assert has_any_of_roles(member=member, role_ids=[999, 200, 888]) is True

    def test_false_when_member_holds_none_of_the_roles(self) -> None:
        """No overlap means no permission."""
        member = _member_with_roles(100)

        assert has_any_of_roles(member=member, role_ids=[999]) is False

    def test_false_when_no_roles_are_configured(self) -> None:
        """An empty list denies everyone, even guild managers."""
        member = _member_with_roles(100)
        member.guild_permissions = MagicMock()
        member.guild_permissions.manage_guild = True

        assert has_any_of_roles(member=member, role_ids=[]) is False

    def test_false_when_member_has_no_roles(self) -> None:
        """A member with no roles never matches."""
        member = _member_with_roles()

        assert has_any_of_roles(member=member, role_ids=[100]) is False


class TestHasAnyRoleFallback:
    """has_any_role keeps the manage_guild fallback for an empty list."""

    def test_empty_list_falls_back_to_manage_guild(self) -> None:
        """With no roles configured, guild managers pass and others do not."""
        manager = _member_with_roles()
        manager.guild_permissions = MagicMock()
        manager.guild_permissions.manage_guild = True
        regular = _member_with_roles()
        regular.guild_permissions = MagicMock()
        regular.guild_permissions.manage_guild = False

        assert has_any_role(member=manager, role_ids=[]) is True
        assert has_any_role(member=regular, role_ids=[]) is False

    def test_non_empty_list_checks_membership_only(self) -> None:
        """With roles configured, manage_guild does not grant access."""
        manager = _member_with_roles(100)
        manager.guild_permissions = MagicMock()
        manager.guild_permissions.manage_guild = True

        assert has_any_role(member=manager, role_ids=[200]) is False
        assert has_any_role(member=manager, role_ids=[100]) is True


class TestDeleteMessage:
    """Tests for delete_message."""

    @staticmethod
    def _make_guild(delete_mock: AsyncMock) -> MagicMock:
        """Build a guild whose channel's partial-message delete uses the given mock.

        Args:
            delete_mock (AsyncMock): Mock wired as the partial message's delete.

        Returns:
            MagicMock: Guild mock resolving channel ID 1 to a text channel.
        """
        channel = MagicMock(spec=discord.TextChannel)
        channel.name = "general"
        channel.get_partial_message.return_value.delete = delete_mock
        guild = MagicMock(spec=discord.Guild)
        guild.name = "Test Guild"
        guild.get_channel.return_value = channel
        return guild

    async def test_returns_true_on_success(self) -> None:
        """A successful deletion returns True."""
        guild = self._make_guild(delete_mock=AsyncMock())

        assert await delete_message(guild=guild, channel_id=1, message_id=2) is True

    async def test_returns_false_when_message_missing(self) -> None:
        """An already-deleted message returns False without raising."""
        delete_mock = AsyncMock(side_effect=discord.NotFound(MagicMock(), "Unknown Message"))
        guild = self._make_guild(delete_mock=delete_mock)

        assert await delete_message(guild=guild, channel_id=1, message_id=2) is False

    async def test_returns_false_on_http_error(self) -> None:
        """A transient Discord error returns False instead of propagating.

        Callers treat delete_message as best-effort; a raised HTTPException
        would roll back their session after other side effects already ran.
        """
        delete_mock = AsyncMock(side_effect=discord.HTTPException(MagicMock(), "Server error"))
        guild = self._make_guild(delete_mock=delete_mock)

        assert await delete_message(guild=guild, channel_id=1, message_id=2) is False


def _role(name: str, *, position: int, managed: bool = False, default: bool = False) -> MagicMock:
    """Build a role mock ordered by ``position`` like ``discord.Role``.

    Args:
        name (str): Role name.
        position (int): Hierarchy position; higher outranks lower.
        managed (bool): Whether an integration owns the role.
        default (bool): Whether this is ``@everyone``.

    Returns:
        MagicMock: Role mock with comparison operators wired to ``position``.
    """
    role = MagicMock(spec=discord.Role)
    role.name = name
    role.position = position
    role.managed = managed
    role.is_default.return_value = default
    role.__ge__ = lambda self, other: self.position >= other.position
    return role


def _guild(*, bot_top: MagicMock | None, owner_id: int = 1) -> MagicMock:
    """Build a guild mock whose bot member has ``bot_top`` as top role.

    Args:
        bot_top (MagicMock | None): Bot's top role, or None when the bot member is unknown.
        owner_id (int): Guild owner ID.

    Returns:
        MagicMock: Guild mock.
    """
    guild = MagicMock(spec=discord.Guild)
    guild.owner_id = owner_id
    if bot_top is None:
        guild.me = None
    else:
        guild.me = MagicMock(spec=discord.Member)
        guild.me.top_role = bot_top
    return guild


def _actor(*, member_id: int, top_role: MagicMock) -> MagicMock:
    """Build an acting member mock.

    Args:
        member_id (int): Member ID.
        top_role (MagicMock): Member's top role.

    Returns:
        MagicMock: Member mock.
    """
    actor = MagicMock(spec=discord.Member)
    actor.id = member_id
    actor.top_role = top_role
    return actor


class TestFindUnassignableRoles:
    """find_unassignable_roles: what the bot and the actor may hand out."""

    def test_accepts_roles_below_bot_and_actor(self) -> None:
        """A plain role under both top roles yields no problem."""
        guild = _guild(bot_top=_role("Bot", position=50))
        actor = _actor(member_id=7, top_role=_role("Mod", position=40))

        result = find_unassignable_roles(
            guild=guild, roles=[_role("Member", position=10)], actor=actor
        )

        assert result == []

    def test_rejects_everyone_and_managed_roles(self) -> None:
        """@everyone and integration roles can never be assigned."""
        guild = _guild(bot_top=_role("Bot", position=50))

        result = find_unassignable_roles(
            guild=guild,
            roles=[
                _role("@everyone", position=0, default=True),
                _role("Nitro Booster", position=5, managed=True),
            ],
        )

        assert result == [
            "@everyone cannot be assigned",
            "@Nitro Booster is managed by an integration",
        ]

    def test_rejects_roles_at_or_above_the_bot(self) -> None:
        """Equal position counts as above: Discord refuses it too."""
        guild = _guild(bot_top=_role("Bot", position=50))

        result = find_unassignable_roles(
            guild=guild, roles=[_role("Admin", position=60), _role("Peer", position=50)]
        )

        assert result == [
            "@Admin is above the bot's top role",
            "@Peer is above the bot's top role",
        ]

    def test_rejects_roles_at_or_above_the_actor(self) -> None:
        """A role the actor could not assign by hand is refused even if the bot could."""
        guild = _guild(bot_top=_role("Bot", position=90))
        actor = _actor(member_id=7, top_role=_role("Mod", position=40))

        result = find_unassignable_roles(
            guild=guild, roles=[_role("Senior Mod", position=45)], actor=actor
        )

        assert result == ["@Senior Mod is above your top role"]

    def test_guild_owner_is_exempt_from_the_actor_check(self) -> None:
        """The owner outranks every role regardless of their top role."""
        guild = _guild(bot_top=_role("Bot", position=90), owner_id=7)
        actor = _actor(member_id=7, top_role=_role("Nothing", position=1))

        result = find_unassignable_roles(
            guild=guild, roles=[_role("Senior Mod", position=45)], actor=actor
        )

        assert result == []

    def test_skips_bot_check_when_bot_member_is_unknown(self) -> None:
        """Without a cached bot member only the actor check applies."""
        guild = _guild(bot_top=None)
        actor = _actor(member_id=7, top_role=_role("Mod", position=40))

        result = find_unassignable_roles(
            guild=guild, roles=[_role("Member", position=10)], actor=actor
        )

        assert result == []
