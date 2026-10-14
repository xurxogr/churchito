"""Pure decisions of the voice tracker: who counts, where, and under which tag.

Everything here is a function of the guild configuration and a Discord
voice state, with no I/O, so the cog's event handlers stay thin and the
rules are testable without a bot.
"""

from typing import Any, NamedTuple

import discord

from discord_bot.activity.config import ConfigKey, TrackedChannelColumn


class OpenSession(NamedTuple):
    """A session the cog keeps open for a member, as remembered in memory."""

    session_id: int
    channel_id: int
    tag: str


class Placement(NamedTuple):
    """Where a member currently counts: a tracked channel and its tag."""

    channel_id: int
    channel_name: str
    tag: str


def tracked_tags(config: dict[str, Any]) -> dict[int, str]:
    """Map of voice channel or category ID to tag from the guild configuration.

    Rows with a missing channel or a blank tag are ignored; tags are trimmed
    and lower-cased so totals never split over spelling differences.

    Args:
        config (dict[str, Any]): Cog configuration of the guild

    Returns:
        dict[int, str]: Channel or category ID to normalized tag
    """
    tags: dict[int, str] = {}
    for row in config.get(ConfigKey.TRACKED_CHANNELS) or []:
        channel = row.get(TrackedChannelColumn.CHANNEL)
        tag = str(row.get(TrackedChannelColumn.TAG) or "").strip().lower()
        if not channel or not tag:
            continue
        tags[int(channel)] = tag
    return tags


def tag_for_channel(channel: discord.abc.GuildChannel, tags: dict[int, str]) -> str | None:
    """Tag a voice channel counts under, listed on its own or through its category.

    A channel listed on its own wins over its category, so one channel of a
    tracked category can carry a different tag.

    Args:
        channel (discord.abc.GuildChannel): Voice channel the member sits in
        tags (dict[int, str]): Tracked channel or category ID to tag

    Returns:
        str | None: Tag of the channel, or None when it is not tracked
    """
    tag = tags.get(channel.id)
    if tag is not None:
        return tag
    return tags.get(channel.category_id) if channel.category_id is not None else None


def is_deafened(voice: discord.VoiceState) -> bool:
    """Whether a member cannot hear: deafened by themselves or by the server.

    A member who cannot hear is never counted, whatever the configuration.

    Args:
        voice (discord.VoiceState): Voice state of the member

    Returns:
        bool: True when self-deafened or server-deafened
    """
    return bool(voice.self_deaf or voice.deaf)


def is_muted(voice: discord.VoiceState) -> bool:
    """Whether a member hears but does not speak: muted by themselves or by the server.

    Args:
        voice (discord.VoiceState): Voice state of the member

    Returns:
        bool: True when self-muted or server-muted
    """
    return bool(voice.self_mute or voice.mute)


def placement_for(
    *, voice: discord.VoiceState | None, tags: dict[int, str], count_muted: bool
) -> Placement | None:
    """Decide whether a voice state counts, and under which channel and tag.

    Args:
        voice (discord.VoiceState | None): Current voice state, None when not in voice
        tags (dict[int, str]): Tracked channel or category ID to tag
        count_muted (bool): Whether members who are muted (but hear) count

    Returns:
        Placement | None: Channel and tag to count under, or None when nothing counts
    """
    if voice is None or voice.channel is None:
        return None
    tag = tag_for_channel(channel=voice.channel, tags=tags)
    if tag is None:
        return None
    if is_deafened(voice):
        return None
    if not count_muted and is_muted(voice):
        return None
    return Placement(channel_id=voice.channel.id, channel_name=voice.channel.name, tag=tag)


def is_in_tracked_channel(voice: discord.VoiceState | None, tags: dict[int, str]) -> bool:
    """Whether the member sits in a tracked channel, muted or not.

    Args:
        voice (discord.VoiceState | None): Current voice state, None when not in voice
        tags (dict[int, str]): Tracked channel or category ID to tag

    Returns:
        bool: True when the channel or its category has a tag
    """
    return (
        voice is not None
        and voice.channel is not None
        and tag_for_channel(channel=voice.channel, tags=tags) is not None
    )


def matches(open_session: OpenSession | None, placement: Placement | None) -> bool:
    """Whether the remembered open session already covers the placement.

    Args:
        open_session (OpenSession | None): Session kept open for the member
        placement (Placement | None): Where the member counts now

    Returns:
        bool: True when nothing has to change
    """
    if open_session is None or placement is None:
        return open_session is None and placement is None
    return open_session.channel_id == placement.channel_id and open_session.tag == placement.tag
