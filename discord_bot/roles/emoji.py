"""Emoji parsing and conversion for role mappings."""

import re
from typing import Any

import discord

# Custom emoji as typed in a command: <:name:id> or <a:name:id>
_CUSTOM_EMOJI_PATTERN = re.compile(r"<a?:([^:]+):(\d+)>")


def parse_emoji(emoji_input: str) -> tuple[str, int | None]:
    """Parse an emoji input string.

    Args:
        emoji_input (str): Emoji string (unicode or <:name:id>).

    Returns:
        tuple[str, int | None]: (emoji_name, emoji_id or None).
    """
    custom_match = _CUSTOM_EMOJI_PATTERN.match(emoji_input)
    if custom_match:
        return custom_match.group(1), int(custom_match.group(2))

    # Unicode emoji
    return emoji_input.strip(), None


def mapping_to_partial_emoji(mapping: dict[str, Any]) -> discord.PartialEmoji | None:
    """Convert a role mapping to the emoji that selects it.

    Args:
        mapping (dict[str, Any]): Role mapping dict.

    Returns:
        discord.PartialEmoji | None: The emoji, or None when the mapping has none.
    """
    emoji_str = mapping.get("emoji")
    emoji_id = mapping.get("emoji_id")

    if not emoji_str:
        return None

    if emoji_id:
        return discord.PartialEmoji(name=emoji_str, id=emoji_id)
    return discord.PartialEmoji(name=emoji_str)


def find_mapping_emoji(
    *, panel_mappings: list[dict[str, Any]], role_id: int
) -> discord.PartialEmoji | None:
    """Find the emoji mapped to a role in a panel.

    Args:
        panel_mappings (list[dict[str, Any]]): Role mappings of the panel.
        role_id (int): Role to look up.

    Returns:
        discord.PartialEmoji | None: The emoji of the first mapping for the role, if any.
    """
    for mapping in panel_mappings:
        mapping_role_id = mapping.get("role_id")
        if mapping_role_id and int(mapping_role_id) == role_id:
            return mapping_to_partial_emoji(mapping)
    return None
