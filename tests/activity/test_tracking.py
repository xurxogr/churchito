"""Tests for the pure voice tracking decisions."""

from typing import Any
from unittest.mock import MagicMock

import discord
import pytest
from discord.activity import ActivityTypes

from discord_bot.activity import tracking
from discord_bot.activity.tracking import OpenSession, Placement
from discord_bot.common.enums.game import Game

FRONT_ID = 101
LOGI_ID = 102
LOBBY_ID = 103
WAR_CATEGORY_ID = 200

CONFIG = {
    "tags": [
        {"tag": "Front", "mode": "cumulative"},
        {"tag": "logi", "mode": "ladder"},
        {"tag": "war", "mode": "cumulative"},
    ],
    "tracked_channels": [
        {"channel": FRONT_ID, "tag": " Front "},
        {"channel": str(LOGI_ID), "tag": "logi"},
        {"channel": None, "tag": "front"},
        {"channel": 999, "tag": "  "},
        {"channel": 998, "tag": "undefined"},
    ],
    "count_muted": False,
}
FRONT = frozenset({"front"})


def voice_state(
    *,
    channel_id: int | None,
    category_id: int | None = None,
    self_mute: bool = False,
    self_deaf: bool = False,
    mute: bool = False,
    deaf: bool = False,
) -> MagicMock:
    """Voice state mock in the given channel with the given flags."""
    state = MagicMock()
    if channel_id is None:
        state.channel = None
    else:
        state.channel = MagicMock()
        state.channel.id = channel_id
        state.channel.name = f"channel-{channel_id}"
        state.channel.category_id = category_id
    state.self_mute = self_mute
    state.self_deaf = self_deaf
    state.mute = mute
    state.deaf = deaf
    return state


def test_tracked_tags_normalizes_and_skips_bad_rows() -> None:
    """Tags are trimmed and lower-cased; rows without channel or a defined tag are dropped."""
    assert tracking.tracked_tags(CONFIG) == {FRONT_ID: FRONT, LOGI_ID: frozenset({"logi"})}
    assert tracking.tracked_tags({}) == {}
    assert tracking.tracked_tags({"tracked_channels": None}) == {}


@pytest.mark.parametrize(
    ("flags", "deafened", "muted"),
    [
        ({}, False, False),
        ({"self_mute": True}, False, True),
        ({"mute": True}, False, True),
        ({"self_deaf": True}, True, False),
        ({"deaf": True}, True, False),
        ({"self_mute": True, "self_deaf": True}, True, True),
    ],
)
def test_is_deafened_and_is_muted(flags: dict[str, bool], deafened: bool, muted: bool) -> None:
    """Deaf flags mean the member cannot hear; mute flags mean they cannot speak."""
    state = voice_state(channel_id=FRONT_ID, **flags)
    assert tracking.is_deafened(state) is deafened
    assert tracking.is_muted(state) is muted


def test_placement_in_tracked_channel() -> None:
    """A member in a tagged channel counts under that channel and tag."""
    tags = tracking.tracked_tags(CONFIG)
    placement = tracking.placement_for(
        voice=voice_state(channel_id=FRONT_ID), tags=tags, count_muted=False
    )
    assert placement == Placement(channel_id=FRONT_ID, channel_name="channel-101", tags=FRONT)


def test_placement_none_outside_tracked_channels() -> None:
    """Untracked channels and no channel at all never count."""
    tags = tracking.tracked_tags(CONFIG)
    assert tracking.placement_for(voice=None, tags=tags, count_muted=True) is None
    assert (
        tracking.placement_for(voice=voice_state(channel_id=None), tags=tags, count_muted=True)
        is None
    )
    assert (
        tracking.placement_for(voice=voice_state(channel_id=LOBBY_ID), tags=tags, count_muted=True)
        is None
    )


def test_placement_respects_count_muted_option() -> None:
    """Muted members count only when the guild keeps the option on."""
    tags = tracking.tracked_tags(CONFIG)
    muted = voice_state(channel_id=LOGI_ID, self_mute=True)
    assert tracking.placement_for(voice=muted, tags=tags, count_muted=False) is None
    counted = tracking.placement_for(voice=muted, tags=tags, count_muted=True)
    assert counted is not None
    assert counted.tags == {"logi"}
    server_muted = voice_state(channel_id=LOGI_ID, mute=True)
    assert tracking.placement_for(voice=server_muted, tags=tags, count_muted=False) is None
    assert tracking.placement_for(voice=server_muted, tags=tags, count_muted=True) is not None


def test_deafened_never_counts() -> None:
    """A member who cannot hear is skipped even when muted members count."""
    tags = tracking.tracked_tags(CONFIG)
    for flags in ({"self_deaf": True}, {"deaf": True}):
        deafened = voice_state(channel_id=FRONT_ID, **flags)
        assert tracking.placement_for(voice=deafened, tags=tags, count_muted=True) is None
        assert tracking.placement_for(voice=deafened, tags=tags, count_muted=False) is None


def test_is_in_tracked_channel() -> None:
    """Presence in a tagged channel is detected regardless of mute state."""
    tags = tracking.tracked_tags(CONFIG)
    assert tracking.is_in_tracked_channel(voice_state(channel_id=FRONT_ID, mute=True), tags)
    assert not tracking.is_in_tracked_channel(voice_state(channel_id=LOBBY_ID), tags)
    assert not tracking.is_in_tracked_channel(voice_state(channel_id=None), tags)
    assert not tracking.is_in_tracked_channel(None, tags)


def test_repeated_channel_counts_under_every_tag() -> None:
    """A channel or category listed in several rows collects all its tags."""
    config = {
        **CONFIG,
        "tracked_channels": [
            {"channel": FRONT_ID, "tag": "front"},
            {"channel": FRONT_ID, "tag": "war"},
            {"channel": FRONT_ID, "tag": "FRONT"},
        ],
    }
    assert tracking.tracked_tags(config) == {FRONT_ID: frozenset({"front", "war"})}


def test_tags_for_channel_adds_its_category() -> None:
    """A channel counts under its own tags and its category's, all together."""
    tags = {WAR_CATEGORY_ID: frozenset({"war"}), LOGI_ID: frozenset({"logi"})}
    in_category = voice_state(channel_id=LOBBY_ID, category_id=WAR_CATEGORY_ID).channel
    listed = voice_state(channel_id=LOGI_ID, category_id=WAR_CATEGORY_ID).channel
    elsewhere = voice_state(channel_id=LOBBY_ID, category_id=999).channel
    no_category = voice_state(channel_id=LOBBY_ID).channel
    assert tracking.tags_for_channel(channel=in_category, tags=tags) == {"war"}
    assert tracking.tags_for_channel(channel=listed, tags=tags) == {"logi", "war"}
    assert tracking.tags_for_channel(channel=elsewhere, tags=tags) == frozenset()
    assert tracking.tags_for_channel(channel=no_category, tags=tags) == frozenset()


def test_placement_and_presence_through_a_tracked_category() -> None:
    """A member in any channel of a tracked category counts under that channel."""
    config = {**CONFIG, "tracked_channels": [{"channel": WAR_CATEGORY_ID, "tag": "War"}]}
    tags = tracking.tracked_tags(config)
    voice = voice_state(channel_id=LOBBY_ID, category_id=WAR_CATEGORY_ID)
    placement = tracking.placement_for(voice=voice, tags=tags, count_muted=True)
    assert placement == Placement(
        channel_id=LOBBY_ID, channel_name="channel-103", tags=frozenset({"war"})
    )
    assert tracking.is_in_tracked_channel(voice, tags)
    assert not tracking.is_in_tracked_channel(voice_state(channel_id=LOBBY_ID), tags)


def playing(name: str) -> discord.Game:
    """A 'Playing <name>' activity."""
    return discord.Game(name=name)


OTHER_ACTIVITIES: list[ActivityTypes] = [
    discord.Spotify(session_id="s", sync_id="t", name="Spotify"),
    discord.CustomActivity(name="AFK"),
    discord.Activity(type=discord.ActivityType.listening, name="Radio"),
]


def test_playing_names_only_keeps_games() -> None:
    """Music, custom statuses and other activity types are not games."""
    activities: list[ActivityTypes] = [
        playing(" Foxhole "),
        discord.Activity(type=discord.ActivityType.playing, name="X"),
    ]
    assert tracking.playing_names([*activities, *OTHER_ACTIVITIES]) == {"foxhole", "x"}
    assert tracking.playing_names(OTHER_ACTIVITIES) == frozenset()


@pytest.mark.parametrize(
    ("activities", "game", "other"),
    [
        ([], Game.FOXHOLE, False),
        (OTHER_ACTIVITIES, Game.FOXHOLE, False),
        ([playing("Foxhole")], Game.FOXHOLE, False),
        ([playing("Anvil Empires")], Game.ANVIL, False),
        ([playing("Counter-Strike 2")], Game.FOXHOLE, True),
        ([playing("Counter-Strike 2"), playing("Foxhole")], Game.FOXHOLE, False),
        ([playing("Foxhole")], Game.ANVIL, True),
        ([playing("Counter-Strike 2")], Game.NONE, False),
        ([playing("Counter-Strike 2")], None, False),
    ],
)
def test_is_playing_other_game(activities: list[Any], game: Game | None, other: bool) -> None:
    """Only a member visibly playing something else, and nothing of the guild's game, is out."""
    assert tracking.is_playing_other_game(activities=activities, required_game=game) is other


def test_placement_skips_members_playing_another_game() -> None:
    """The game check sits next to the mute check and keeps the member a participant."""
    tags = tracking.tracked_tags(CONFIG)
    voice = voice_state(channel_id=FRONT_ID)
    other = [playing("Counter-Strike 2")]

    assert (
        tracking.placement_for(
            voice=voice,
            tags=tags,
            count_muted=True,
            activities=other,
            required_game=Game.FOXHOLE,
        )
        is None
    )
    assert tracking.placement_for(
        voice=voice, tags=tags, count_muted=True, activities=other, required_game=None
    ) == Placement(channel_id=FRONT_ID, channel_name="channel-101", tags=FRONT)
    assert tracking.is_in_tracked_channel(voice, tags)


def _open(tag: str, channel_id: int = FRONT_ID) -> OpenSession:
    """Open session mock for a tag."""
    return OpenSession(session_id=hash((tag, channel_id)), channel_id=channel_id, tag=tag)


def _placement(*tags: str, channel_id: int = FRONT_ID) -> Placement:
    """Placement in a channel under the given tags."""
    return Placement(channel_id=channel_id, channel_name="x", tags=frozenset(tags))


def test_session_changes_open_and_close_per_tag() -> None:
    """Tags still counted stay open; dropped tags close; new tags open."""
    current = {"front": _open("front"), "war": _open("war")}

    changes = tracking.session_changes(current=current, placement=_placement("front", "logi"))

    assert changes.close == (current["war"],)
    assert changes.open == {"logi"}


def test_session_changes_nothing_when_unchanged() -> None:
    """Same channel and tags: nothing to do."""
    current = {"front": _open("front")}

    assert tracking.session_changes(current=current, placement=_placement("front")) == (
        tracking.SessionChanges(close=(), open=frozenset())
    )
    assert tracking.session_changes(current={}, placement=None) == (
        tracking.SessionChanges(close=(), open=frozenset())
    )


def test_session_changes_moving_channel_reopens_every_tag() -> None:
    """Another channel with the same tag still restarts the session so it records the channel."""
    current = {"war": _open("war"), "front": _open("front")}

    changes = tracking.session_changes(
        current=current, placement=_placement("war", channel_id=LOGI_ID)
    )

    assert changes.close == (current["front"], current["war"])
    assert changes.open == {"war"}


def test_session_changes_leaving_closes_everything() -> None:
    """No placement closes every open session."""
    current = {"front": _open("front"), "war": _open("war")}

    changes = tracking.session_changes(current=current, placement=None)

    assert changes.close == (current["front"], current["war"])
    assert changes.open == frozenset()
