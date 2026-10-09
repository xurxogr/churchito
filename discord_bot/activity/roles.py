"""Activity role rules: who earned a role from their voice hours.

Pure functions over the guild configuration and the minutes already summed
by the service; the Discord side lives in ``role_sync``.
"""

from typing import Any, NamedTuple

from discord_bot.activity.config import ConfigKey, RoleRuleColumn

MINUTES_PER_HOUR = 60


class RoleRule(NamedTuple):
    """A rule granting a role at a number of counted minutes, optionally of one tag."""

    tag: str | None
    min_minutes: int
    role_id: int


def role_rules(config: dict[str, Any]) -> list[RoleRule]:
    """Rules from the guild configuration, with tags normalized like the tracker does.

    Rows without a role or a positive hour threshold are ignored.

    Args:
        config (dict[str, Any]): Cog configuration of the guild

    Returns:
        list[RoleRule]: Rules in table order
    """
    rules: list[RoleRule] = []
    for row in config.get(ConfigKey.ROLE_RULES) or []:
        role = row.get(RoleRuleColumn.ROLE)
        hours = row.get(RoleRuleColumn.MIN_HOURS)
        if not role or not isinstance(hours, int) or hours <= 0:
            continue
        tag = str(row.get(RoleRuleColumn.TAG) or "").strip().lower() or None
        rules.append(RoleRule(tag=tag, min_minutes=hours * MINUTES_PER_HOUR, role_id=int(role)))
    return rules


def users_reaching(*, rule: RoleRule, minutes_by_user: dict[int, int]) -> set[int]:
    """Members whose counted minutes satisfy the rule.

    Args:
        rule (RoleRule): Rule to apply
        minutes_by_user (dict[int, int]): Minutes already summed for the rule's tag

    Returns:
        set[int]: User IDs at or above the threshold
    """
    return {user_id for user_id, minutes in minutes_by_user.items() if minutes >= rule.min_minutes}
