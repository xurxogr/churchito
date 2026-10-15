"""Tests for the activity configuration validators, alone and against each other."""

from typing import Any

import pytest

from discord_bot.activity.validation import (
    validate_role_rules,
    validate_tag_references,
    validate_tags,
    validate_tracked_channels,
)

ROLE_A = 501
ROLE_B = 502
ROLE_C = 503


def _tags(**modes: str) -> list[dict[str, Any]]:
    """Tags table rows from tag=mode pairs."""
    return [{"tag": tag, "mode": mode} for tag, mode in modes.items()]


class TestTags:
    """The tags table."""

    def test_accepts_distinct_tags(self) -> None:
        """Different tags with a known mode pass."""
        assert validate_tags(_tags(front="cumulative", logi="ladder")) is None
        assert validate_tags([]) is None

    @pytest.mark.parametrize(
        ("rows", "message"),
        [
            ([{"tag": "  ", "mode": "cumulative"}], "Row 1: the tag cannot be blank"),
            (
                [{"tag": "Front", "mode": "cumulative"}, {"tag": " front", "mode": "ladder"}],
                "Row 2: the tag 'front' is already in the table",
            ),
            ([{"tag": "front", "mode": "other"}], "Row 1: choose how the roles"),
        ],
    )
    def test_rejects_bad_rows(self, rows: list[dict[str, Any]], message: str) -> None:
        """Blank, repeated (whatever the spelling) and unknown modes are rejected."""
        error = validate_tags(rows)
        assert error is not None
        assert error.startswith(message)


class TestTrackedChannels:
    """The tracked channels table."""

    def test_same_channel_under_several_tags(self) -> None:
        """Repeating a channel with another tag is how it counts under several."""
        rows = [
            {"channel": 1, "tag": "front"},
            {"channel": 1, "tag": "war"},
            {"channel": 2, "tag": "front"},
        ]
        assert validate_tracked_channels(rows) is None
        assert validate_tracked_channels([]) is None

    def test_rejects_same_channel_and_tag_twice(self) -> None:
        """The same pair, whatever the spelling, is a mistake."""
        rows = [{"channel": 1, "tag": "front"}, {"channel": 1, "tag": " Front"}]
        assert validate_tracked_channels(rows) == (
            "Row 2: the same channel already has the tag 'front'"
        )

    def test_rejects_missing_tag(self) -> None:
        """Every row needs a tag."""
        assert validate_tracked_channels([{"channel": 1, "tag": ""}]) == "Row 1: choose a tag"


class TestRoleRules:
    """The role rules table."""

    def test_accepts_distinct_rules(self) -> None:
        """Different tags or roles may coexist, including the same role for two tags."""
        rows = [
            {"tag": "front", "min_hours": 10, "role": ROLE_A},
            {"tag": "logi", "min_hours": 5, "role": ROLE_A},
            {"tag": "front", "min_hours": 1, "role": ROLE_B},
        ]
        assert validate_role_rules(rows) is None
        assert validate_role_rules([]) is None

    @pytest.mark.parametrize("hours", [0, -3, "5", 2.5, True, None])
    def test_rejects_bad_hours(self, hours: Any) -> None:
        """Hours must be a whole number of at least one."""
        error = validate_role_rules([{"tag": "front", "min_hours": hours, "role": ROLE_A}])
        assert error is not None
        assert error.startswith("Row 1")

    def test_rejects_missing_tag(self) -> None:
        """Every rule counts the hours of one tag."""
        rows = [{"tag": "", "min_hours": 1, "role": ROLE_A}]
        assert validate_role_rules(rows) == "Row 1: choose a tag"

    def test_rejects_duplicate_tag_and_role(self) -> None:
        """The same tag and role cannot appear twice, whatever the spelling of the tag."""
        rows = [
            {"tag": "Front", "min_hours": 10, "role": ROLE_A},
            {"tag": " front ", "min_hours": 20, "role": ROLE_A},
        ]
        assert validate_role_rules(rows) == "Row 2: there is already a rule for this tag and role"


class TestTagReferences:
    """The tables checked against each other."""

    def test_consistent_configuration(self) -> None:
        """Defined tags, a sound ladder and an empty configuration pass."""
        config = {
            "tags": _tags(Front="cumulative", Rank="ladder"),
            "tracked_channels": [{"channel": 1, "tag": "front"}, {"channel": 1, "tag": "RANK"}],
            "role_rules": [
                {"tag": "rank", "min_hours": 10, "role": ROLE_A},
                {"tag": "rank", "min_hours": 20, "role": ROLE_B},
                {"tag": "front", "min_hours": 5, "role": ROLE_C},
            ],
        }
        assert validate_tag_references(config) is None
        assert validate_tag_references({}) is None

    def test_rejects_undefined_tags(self) -> None:
        """Channels and rules can only use tags of the tags table, each reported once."""
        config = {
            "tags": _tags(front="cumulative"),
            "tracked_channels": [{"channel": 1, "tag": "logi"}, {"channel": 2, "tag": "Logi"}],
            "tracked_text_channels": [{"channel": 3, "tag": "chat"}],
            "role_rules": [{"tag": "war", "min_hours": 1, "role": ROLE_A}],
        }
        assert validate_tag_references(config) == (
            "Tag 'logi' is used by the tracked voice channels but not defined in the tags table; "
            "Tag 'chat' is used by the tracked text channels but not defined in the tags table; "
            "Tag 'war' is used by the role rules but not defined in the tags table"
        )

    def test_rejects_ladder_steps_at_the_same_hours(self) -> None:
        """Two steps of a ladder at the same hours have no order."""
        config = {
            "tags": _tags(rank="ladder"),
            "role_rules": [
                {"tag": "rank", "min_hours": 10, "role": ROLE_A},
                {"tag": "rank", "min_hours": 10, "role": ROLE_B},
            ],
        }
        assert validate_tag_references(config) == "Ladder tag 'rank' has two steps at 10 hours"

    def test_rejects_ladder_role_granted_by_another_tag(self) -> None:
        """The ladder would take it away and the other tag give it back on every check."""
        config = {
            "tags": _tags(rank="ladder", front="cumulative"),
            "role_rules": [
                {"tag": "rank", "min_hours": 10, "role": ROLE_A},
                {"tag": "front", "min_hours": 5, "role": ROLE_A},
            ],
        }
        assert validate_tag_references(config) == (
            f"<@&{ROLE_A}> belongs to the ladder of 'rank' and cannot be granted by other tags"
        )
