"""Tests for granting and removing activity roles on Discord."""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from discord_bot.activity.role_sync import (
    ROLE_GRANT_REASON,
    ROLE_REMOVE_REASON,
    ROLE_STEP_REASON,
    GrantReport,
    grant_role,
    remove_role_from_everyone,
    revoke_role,
)


def make_member(user_id: int, *, roles: list[MagicMock] | None = None) -> MagicMock:
    """Member mock with async role editing."""
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.display_name = f"member-{user_id}"
    member.roles = roles or []
    member.add_roles = AsyncMock()
    member.remove_roles = AsyncMock()
    return member


@pytest.fixture
def role() -> MagicMock:
    """Role mock."""
    role = MagicMock(spec=discord.Role)
    role.id = 501
    role.name = "Veteran"
    role.members = []
    return role


@pytest.fixture
def guild() -> MagicMock:
    """Guild mock resolving members from a dict."""
    guild = MagicMock(spec=discord.Guild)
    guild.name = "Test Guild"
    guild.members_by_id = {}
    guild.get_member = MagicMock(side_effect=lambda user_id: guild.members_by_id.get(user_id))
    return guild


@pytest.mark.asyncio
async def test_grant_role_counts_granted_already_and_failed(
    guild: MagicMock, role: MagicMock
) -> None:
    """Each member ends up in exactly one bucket; missing members are skipped."""
    fresh = make_member(1)
    holder = make_member(2, roles=[role])
    failing = make_member(3)
    failing.add_roles = AsyncMock(side_effect=discord.HTTPException(MagicMock(), "nope"))
    guild.members_by_id = {1: fresh, 2: holder, 3: failing}

    report = await grant_role(guild=guild, role=role, user_ids={1, 2, 3, 4})

    assert report == GrantReport(granted=1, already=1, failed=1)
    assert report.changed is True
    fresh.add_roles.assert_awaited_once_with(role, reason=ROLE_GRANT_REASON)
    holder.add_roles.assert_not_awaited()


@pytest.mark.asyncio
async def test_grant_role_with_nobody(guild: MagicMock, role: MagicMock) -> None:
    """An empty set changes nothing."""
    report = await grant_role(guild=guild, role=role, user_ids=set())
    assert report == GrantReport(granted=0, already=0, failed=0)
    assert report.changed is False


@pytest.mark.asyncio
async def test_remove_role_from_everyone(guild: MagicMock, role: MagicMock) -> None:
    """The role is removed from every holder; failures are counted out."""
    ok = make_member(1, roles=[role])
    failing = make_member(2, roles=[role])
    failing.remove_roles = AsyncMock(side_effect=discord.HTTPException(MagicMock(), "nope"))
    role.members = [ok, failing]

    removed = await remove_role_from_everyone(guild=guild, role=role)

    assert removed == 1
    ok.remove_roles.assert_awaited_once_with(role, reason=ROLE_REMOVE_REASON)


@pytest.mark.asyncio
async def test_revoke_role_only_from_listed_holders(guild: MagicMock, role: MagicMock) -> None:
    """Listed members holding the role lose it; the rest and failures are left out."""
    holder = make_member(1, roles=[role])
    without = make_member(2)
    failing = make_member(3, roles=[role])
    failing.remove_roles = AsyncMock(side_effect=discord.HTTPException(MagicMock(), "nope"))
    guild.members_by_id = {1: holder, 2: without, 3: failing}

    removed = await revoke_role(guild=guild, role=role, user_ids={1, 2, 3, 4})

    assert removed == 1
    holder.remove_roles.assert_awaited_once_with(role, reason=ROLE_STEP_REASON)
    without.remove_roles.assert_not_awaited()
