"""Validation of the activity configuration tables, alone and against each other."""

from typing import Any

from discord_bot.activity.enums import (
    ConfigKey,
    RoleRuleColumn,
    TagColumn,
    TagMode,
    TrackedChannelColumn,
)
from discord_bot.activity.tags import normalize_tag, tag_modes

MIN_HOURS_LOWER_BOUND = 1

# Options whose saved values must agree with each other
CROSS_CHECKED_KEYS = frozenset(
    {
        ConfigKey.TAGS,
        ConfigKey.TRACKED_CHANNELS,
        ConfigKey.TRACKED_TEXT_CHANNELS,
        ConfigKey.ROLE_RULES,
    }
)


def validate_tags(value: Any) -> str | None:
    """Reject a tags table with blank, repeated or unknown-mode rows.

    Args:
        value (Any): Table rows as submitted

    Returns:
        str | None: Error message, or None when the rows are consistent
    """
    seen: set[str] = set()
    for index, row in enumerate(value, start=1):
        tag = normalize_tag(row.get(TagColumn.TAG))
        if not tag:
            return f"Row {index}: the tag cannot be blank"
        if tag in seen:
            return f"Row {index}: the tag '{tag}' is already in the table"
        if row.get(TagColumn.MODE) not in tuple(TagMode):
            return f"Row {index}: choose how the roles of the tag are granted"
        seen.add(tag)
    return None


def validate_tracked_channels(value: Any) -> str | None:
    """Reject rows without a tag or giving the same channel the same tag twice.

    Shared by the voice and text tables; a channel (or category) may appear in
    several rows to count for several tags.

    Args:
        value (Any): Table rows as submitted

    Returns:
        str | None: Error message, or None when the rows are consistent
    """
    seen: set[tuple[Any, str]] = set()
    for index, row in enumerate(value, start=1):
        tag = normalize_tag(row.get(TrackedChannelColumn.TAG))
        if not tag:
            return f"Row {index}: choose a tag"
        key = (row.get(TrackedChannelColumn.CHANNEL), tag)
        if key in seen:
            return f"Row {index}: the same channel already has the tag '{tag}'"
        seen.add(key)
    return None


def validate_role_rules(value: Any) -> str | None:
    """Reject rules without a tag, without a positive hour threshold or repeated.

    Args:
        value (Any): Table rows as submitted

    Returns:
        str | None: Error message, or None when the rows are consistent
    """
    seen: set[tuple[str, Any]] = set()
    for index, row in enumerate(value, start=1):
        hours = row.get(RoleRuleColumn.MIN_HOURS)
        if not isinstance(hours, int) or isinstance(hours, bool) or hours < MIN_HOURS_LOWER_BOUND:
            return f"Row {index}: the minimum hours must be a whole number of at least 1"
        tag = normalize_tag(row.get(RoleRuleColumn.TAG))
        if not tag:
            return f"Row {index}: choose a tag"
        key = (tag, row.get(RoleRuleColumn.ROLE))
        if key in seen:
            return f"Row {index}: there is already a rule for this tag and role"
        seen.add(key)
    return None


def _unknown_tags(*, rows: list[dict[str, Any]], column: str, known: set[str]) -> list[str]:
    """Tags referenced by a table that are not defined, in order of appearance.

    Args:
        rows (list[dict[str, Any]]): Table rows
        column (str): Column holding the tag
        known (set[str]): Defined tags

    Returns:
        list[str]: Unknown tags, without repeats
    """
    unknown: list[str] = []
    for row in rows:
        tag = normalize_tag(row.get(column))
        if tag and tag not in known and tag not in unknown:
            unknown.append(tag)
    return unknown


def _ladder_errors(*, rules: list[dict[str, Any]], modes: dict[str, TagMode]) -> list[str]:
    """Ladder tags need distinct step hours and roles no other tag grants.

    A ladder removes its lower roles, so a role another tag also grants would
    be taken away and given back on every check.

    Args:
        rules (list[dict[str, Any]]): Role rule rows
        modes (dict[str, TagMode]): Defined tags and their mode

    Returns:
        list[str]: Error messages
    """
    errors: list[str] = []
    tags_by_role: dict[Any, set[str]] = {}
    hours_by_tag: dict[str, set[Any]] = {}
    for row in rules:
        tag = normalize_tag(row.get(RoleRuleColumn.TAG))
        tags_by_role.setdefault(row.get(RoleRuleColumn.ROLE), set()).add(tag)
        if modes.get(tag) != TagMode.LADDER:
            continue
        hours = row.get(RoleRuleColumn.MIN_HOURS)
        if hours in hours_by_tag.setdefault(tag, set()):
            errors.append(f"Ladder tag '{tag}' has two steps at {hours} hours")
        hours_by_tag[tag].add(hours)
    for role, tags in tags_by_role.items():
        ladders = sorted(tag for tag in tags if modes.get(tag) == TagMode.LADDER)
        if ladders and len(tags) > 1:
            errors.append(
                f"<@&{role}> belongs to the ladder of '{ladders[0]}' and cannot be granted "
                f"by other tags"
            )
    return errors


def validate_tag_references(config: dict[str, Any]) -> str | None:
    """Check the tables against each other: every tag used is defined and ladders are sound.

    Args:
        config (dict[str, Any]): Cog configuration with the values about to be saved

    Returns:
        str | None: Combined error message, or None when the configuration is consistent
    """
    modes = tag_modes(config)
    known = set(modes)
    rules = config.get(ConfigKey.ROLE_RULES) or []
    errors = [
        f"Tag '{tag}' is used by the {table} but not defined in the tags table"
        for table, key in (
            ("tracked voice channels", ConfigKey.TRACKED_CHANNELS),
            ("tracked text channels", ConfigKey.TRACKED_TEXT_CHANNELS),
        )
        for tag in _unknown_tags(
            rows=config.get(key) or [], column=TrackedChannelColumn.TAG, known=known
        )
    ]
    errors.extend(
        f"Tag '{tag}' is used by the role rules but not defined in the tags table"
        for tag in _unknown_tags(rows=rules, column=RoleRuleColumn.TAG, known=known)
    )
    errors.extend(_ladder_errors(rules=rules, modes=modes))
    return "; ".join(errors) if errors else None
