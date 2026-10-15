"""The tags defined in the guild configuration and how their roles are granted."""

from typing import Any

from discord_bot.activity.enums import ConfigKey, TagColumn, TagMode


def normalize_tag(value: Any) -> str:
    """Trim and lower-case a tag so totals never split over spelling differences.

    Args:
        value (Any): Tag as stored, possibly None

    Returns:
        str: Normalized tag, empty when blank
    """
    return str(value or "").strip().lower()


def tag_modes(config: dict[str, Any]) -> dict[str, TagMode]:
    """Defined tags and their role mode, in table order.

    Rows with a blank tag are ignored and an unknown mode falls back to
    cumulative; the first row of a repeated tag wins.

    Args:
        config (dict[str, Any]): Cog configuration of the guild

    Returns:
        dict[str, TagMode]: Normalized tag to mode
    """
    modes: dict[str, TagMode] = {}
    for row in config.get(ConfigKey.TAGS) or []:
        tag = normalize_tag(row.get(TagColumn.TAG))
        if not tag or tag in modes:
            continue
        try:
            modes[tag] = TagMode(row.get(TagColumn.MODE))
        except ValueError:
            modes[tag] = TagMode.CUMULATIVE
    return modes
