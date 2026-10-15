"""Activity role rules: who earned a role from their voice hours.

Pure functions over the guild configuration and the minutes already summed
by the service; the Discord side lives in ``role_sync``.
"""

from typing import Any, NamedTuple

from discord_bot.activity.enums import ConfigKey, RoleRuleColumn, TagMode
from discord_bot.activity.tags import normalize_tag, tag_modes

MINUTES_PER_HOUR = 60


class RoleRule(NamedTuple):
    """A rule granting a role at a number of minutes counted under one tag."""

    tag: str
    min_minutes: int
    role_id: int


class RoleTargets(NamedTuple):
    """Who must hold and who must lose each role of one tag."""

    grant: dict[int, frozenset[int]]
    revoke: dict[int, frozenset[int]]


def role_rules(config: dict[str, Any]) -> list[RoleRule]:
    """Rules from the guild configuration, with tags normalized like the tracker does.

    Rows without a role, without a positive hour threshold or whose tag is
    not defined are ignored.

    Args:
        config (dict[str, Any]): Cog configuration of the guild

    Returns:
        list[RoleRule]: Rules in table order
    """
    defined = tag_modes(config)
    rules: list[RoleRule] = []
    for row in config.get(ConfigKey.ROLE_RULES) or []:
        role = row.get(RoleRuleColumn.ROLE)
        hours = row.get(RoleRuleColumn.MIN_HOURS)
        tag = normalize_tag(row.get(RoleRuleColumn.TAG))
        if not role or not isinstance(hours, int) or hours <= 0 or tag not in defined:
            continue
        rules.append(RoleRule(tag=tag, min_minutes=hours * MINUTES_PER_HOUR, role_id=int(role)))
    return rules


def role_targets(
    *, rules: list[RoleRule], mode: TagMode, minutes_by_user: dict[int, int]
) -> RoleTargets:
    """Decide who holds each role of one tag.

    Cumulative: every role whose hours a member reached. Ladder: only the
    role of the highest step reached, and the tag's other roles are taken
    from that member.

    Args:
        rules (list[RoleRule]): Rules of a single tag
        mode (TagMode): How the tag's roles combine
        minutes_by_user (dict[int, int]): Minutes counted under the tag

    Returns:
        RoleTargets: Members to grant and to revoke, per role
    """
    grant: dict[int, set[int]] = {rule.role_id: set() for rule in rules}
    revoke: dict[int, set[int]] = {rule.role_id: set() for rule in rules}
    steps = sorted(rules, key=lambda rule: rule.min_minutes)
    for user_id, minutes in minutes_by_user.items():
        reached = [rule for rule in steps if minutes >= rule.min_minutes]
        if not reached:
            continue
        held = reached if mode == TagMode.CUMULATIVE else reached[-1:]
        held_roles = {rule.role_id for rule in held}
        for role_id in held_roles:
            grant[role_id].add(user_id)
        if mode == TagMode.LADDER:
            for rule in steps:
                if rule.role_id not in held_roles:
                    revoke[rule.role_id].add(user_id)
    return RoleTargets(
        grant={role: frozenset(users) for role, users in grant.items()},
        revoke={role: frozenset(users) for role, users in revoke.items() if users},
    )
