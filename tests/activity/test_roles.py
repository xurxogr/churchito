"""Tests for the pure activity role rule helpers."""

from discord_bot.activity.enums import TagMode
from discord_bot.activity.roles import RoleRule, RoleTargets, role_rules, role_targets
from discord_bot.activity.tags import normalize_tag, tag_modes

ROLE_A = 501
ROLE_B = 502
ROLE_C = 503

# Soldier at 10 hours, veteran at 20, elite at 40; listed out of order
STEPS = [
    RoleRule(tag="rank", min_minutes=1200, role_id=ROLE_B),
    RoleRule(tag="rank", min_minutes=600, role_id=ROLE_A),
    RoleRule(tag="rank", min_minutes=2400, role_id=ROLE_C),
]
MINUTES = {1: 300, 2: 600, 3: 1500, 4: 3000}


def test_normalize_tag() -> None:
    """Tags are trimmed and lower-cased; None becomes blank."""
    assert normalize_tag(" Front ") == "front"
    assert normalize_tag(None) == ""


def test_tag_modes_skip_blank_repeated_and_default_unknown_mode() -> None:
    """The first row of a tag wins and an unknown mode is cumulative."""
    config = {
        "tags": [
            {"tag": " Rank ", "mode": "ladder"},
            {"tag": "rank", "mode": "cumulative"},
            {"tag": "", "mode": "ladder"},
            {"tag": "front", "mode": "bogus"},
        ]
    }
    assert tag_modes(config) == {"rank": TagMode.LADDER, "front": TagMode.CUMULATIVE}
    assert tag_modes({}) == {}


def test_role_rules_normalizes_tags_and_skips_bad_rows() -> None:
    """Hours become minutes, tags are normalized, and incomplete or undefined rows are dropped."""
    config = {
        "tags": [{"tag": "front", "mode": "cumulative"}, {"tag": "x", "mode": "cumulative"}],
        "role_rules": [
            {"tag": " Front ", "min_hours": 10, "role": ROLE_A},
            {"tag": "", "min_hours": 2, "role": str(ROLE_B)},
            {"tag": "undefined", "min_hours": 2, "role": ROLE_B},
            {"tag": "x", "min_hours": 0, "role": ROLE_A},
            {"tag": "x", "min_hours": "5", "role": ROLE_A},
            {"tag": "x", "min_hours": 5, "role": None},
        ],
    }
    assert role_rules(config) == [RoleRule(tag="front", min_minutes=600, role_id=ROLE_A)]
    assert role_rules({}) == []


def test_cumulative_grants_every_role_reached() -> None:
    """Each member holds every step reached; nothing is taken."""
    targets = role_targets(rules=STEPS, mode=TagMode.CUMULATIVE, minutes_by_user=MINUTES)

    assert targets == RoleTargets(
        grant={ROLE_A: frozenset({2, 3, 4}), ROLE_B: frozenset({3, 4}), ROLE_C: frozenset({4})},
        revoke={},
    )


def test_ladder_keeps_only_the_highest_step() -> None:
    """Each member holds only the top step reached and loses the other steps."""
    targets = role_targets(rules=STEPS, mode=TagMode.LADDER, minutes_by_user=MINUTES)

    assert targets == RoleTargets(
        grant={ROLE_A: frozenset({2}), ROLE_B: frozenset({3}), ROLE_C: frozenset({4})},
        revoke={ROLE_A: frozenset({3, 4}), ROLE_B: frozenset({2, 4}), ROLE_C: frozenset({2, 3})},
    )


def test_no_minutes_no_changes() -> None:
    """Without counted time nobody is granted or revoked anything."""
    targets = role_targets(rules=STEPS, mode=TagMode.LADDER, minutes_by_user={})

    assert targets.grant == {ROLE_A: frozenset(), ROLE_B: frozenset(), ROLE_C: frozenset()}
    assert targets.revoke == {}
