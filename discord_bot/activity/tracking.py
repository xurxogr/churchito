"""Pure decisions of the voice tracker: who counts, where, and under which tags.

Everything here is a function of the guild configuration and a Discord
voice state, with no I/O, so the cog's event handlers stay thin and the
rules are testable without a bot.
"""

from collections.abc import Sequence
from typing import Any, NamedTuple

import discord
from discord.activity import ActivityTypes

from discord_bot.activity.enums import ConfigKey, TrackedChannelColumn
from discord_bot.activity.tags import normalize_tag, tag_modes
from discord_bot.common.enums.game import Game


class OpenSession(NamedTuple):
    """A session the cog keeps open for a member, as remembered in memory."""

    session_id: int
    channel_id: int
    tag: str


class Placement(NamedTuple):
    """Where a member currently counts: a tracked channel and its tags."""

    channel_id: int
    channel_name: str
    tags: frozenset[str]


class SessionChanges(NamedTuple):
    """Sessions to close and tags to open sessions for, to match a placement."""

    close: tuple[OpenSession, ...]
    open: frozenset[str]


def tracked_tags(
    config: dict[str, Any], key: ConfigKey = ConfigKey.TRACKED_CHANNELS
) -> dict[int, frozenset[str]]:
    """Map of channel or category ID to its tags from one of the tracked channel tables.

    Only tags defined in the tags table count; rows with a missing channel
    or an unknown tag are ignored.

    Args:
        config (dict[str, Any]): Cog configuration of the guild
        key (ConfigKey): Table to read, the voice channels by default

    Returns:
        dict[int, frozenset[str]]: Channel or category ID to normalized tags
    """
    defined = tag_modes(config)
    tags: dict[int, frozenset[str]] = {}
    for row in config.get(key) or []:
        channel = row.get(TrackedChannelColumn.CHANNEL)
        tag = normalize_tag(row.get(TrackedChannelColumn.TAG))
        if not channel or tag not in defined:
            continue
        tags[int(channel)] = tags.get(int(channel), frozenset()) | {tag}
    return tags


def tags_for_channel(
    *, channel: discord.abc.GuildChannel, tags: dict[int, frozenset[str]]
) -> frozenset[str]:
    """Tags a voice channel counts under: its own plus its category's.

    Args:
        channel (discord.abc.GuildChannel): Voice channel the member sits in
        tags (dict[int, frozenset[str]]): Tracked channel or category ID to tags

    Returns:
        frozenset[str]: Tags of the channel, empty when it is not tracked
    """
    own = tags.get(channel.id, frozenset())
    if channel.category_id is None:
        return own
    return own | tags.get(channel.category_id, frozenset())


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


def playing_names(activities: Sequence[ActivityTypes]) -> frozenset[str]:
    """Lower-cased names of the games a member shows as playing.

    Args:
        activities (Sequence[ActivityTypes]): Activities of the member

    Returns:
        frozenset[str]: Game names; empty when the member shows no game
    """
    return frozenset(
        activity.name.strip().lower()
        for activity in activities
        if isinstance(activity, discord.Game | discord.Activity)
        and activity.type == discord.ActivityType.playing
        and activity.name
    )


def is_playing_other_game(
    *, activities: Sequence[ActivityTypes], required_game: Game | None
) -> bool:
    """Whether a member shows a game and none of the games shown is the guild's.

    Members who show no game (or hide their activity) are given the benefit
    of the doubt. The guild's game matches any name containing it, so
    "Anvil Empires" counts as Anvil.

    Args:
        activities (Sequence[ActivityTypes]): Activities of the member
        required_game (Game | None): Game the member must be playing, None to skip the check

    Returns:
        bool: True when the member is visibly playing something else
    """
    if required_game is None or required_game == Game.NONE:
        return False
    names = playing_names(activities)
    return bool(names) and not any(required_game.value in name for name in names)


def placement_for(
    *,
    voice: discord.VoiceState | None,
    tags: dict[int, frozenset[str]],
    count_muted: bool,
    activities: Sequence[ActivityTypes] = (),
    required_game: Game | None = None,
) -> Placement | None:
    """Decide whether a voice state counts, and under which channel and tag.

    Args:
        voice (discord.VoiceState | None): Current voice state, None when not in voice
        tags (dict[int, frozenset[str]]): Tracked channel or category ID to tags
        count_muted (bool): Whether members who are muted (but hear) count
        activities (Sequence[ActivityTypes]): Activities of the member
        required_game (Game | None): Guild's game; members visibly playing another one
            don't count. None counts whatever they play

    Returns:
        Placement | None: Channel and tags to count under, or None when nothing counts
    """
    if voice is None or voice.channel is None:
        return None
    channel_tags = tags_for_channel(channel=voice.channel, tags=tags)
    if not channel_tags:
        return None
    if is_deafened(voice):
        return None
    if not count_muted and is_muted(voice):
        return None
    if is_playing_other_game(activities=activities, required_game=required_game):
        return None
    return Placement(
        channel_id=voice.channel.id, channel_name=voice.channel.name, tags=channel_tags
    )


def is_in_tracked_channel(
    voice: discord.VoiceState | None, tags: dict[int, frozenset[str]]
) -> bool:
    """Whether the member sits in a tracked channel, muted or not.

    Args:
        voice (discord.VoiceState | None): Current voice state, None when not in voice
        tags (dict[int, frozenset[str]]): Tracked channel or category ID to tags

    Returns:
        bool: True when the channel or its category has a tag
    """
    return (
        voice is not None
        and voice.channel is not None
        and bool(tags_for_channel(channel=voice.channel, tags=tags))
    )


def session_changes(
    *, current: dict[str, OpenSession], placement: Placement | None
) -> SessionChanges:
    """What to close and open so the member's sessions match where they count now.

    A session stays open while the member keeps counting under its tag in the
    same channel; moving channel closes and reopens every tag.

    Args:
        current (dict[str, OpenSession]): Sessions kept open for the member, by tag
        placement (Placement | None): Where the member counts now, None when nowhere

    Returns:
        SessionChanges: Sessions to close and tags to open
    """
    wanted = frozenset() if placement is None else placement.tags
    kept = {
        tag
        for tag, open_session in current.items()
        if placement is not None
        and tag in wanted
        and open_session.channel_id == placement.channel_id
    }
    return SessionChanges(
        close=tuple(current[tag] for tag in sorted(current) if tag not in kept),
        open=wanted - kept,
    )
