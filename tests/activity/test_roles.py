"""Tests for the pure activity role rule helpers."""

from discord_bot.activity.roles import RoleRule, role_rules, users_reaching

ROLE_A = 501
ROLE_B = 502


def test_role_rules_normalizes_tags_and_skips_bad_rows() -> None:
    """Hours become minutes, tags are normalized, and incomplete rows are dropped."""
    config = {
        "role_rules": [
            {"tag": " Front ", "min_hours": 10, "role": ROLE_A},
            {"tag": "", "min_hours": 2, "role": str(ROLE_B)},
            {"tag": "x", "min_hours": 0, "role": ROLE_A},
            {"tag": "x", "min_hours": "5", "role": ROLE_A},
            {"tag": "x", "min_hours": 5, "role": None},
        ]
    }
    assert role_rules(config) == [
        RoleRule(tag="front", min_minutes=600, role_id=ROLE_A),
        RoleRule(tag=None, min_minutes=120, role_id=ROLE_B),
    ]
    assert role_rules({}) == []


def test_users_reaching_threshold() -> None:
    """Members at or above the minutes qualify; the rest do not."""
    rule = RoleRule(tag=None, min_minutes=120, role_id=ROLE_A)
    minutes = {1: 119, 2: 120, 3: 500}
    assert users_reaching(rule=rule, minutes_by_user=minutes) == {2, 3}
    assert users_reaching(rule=rule, minutes_by_user={}) == set()
