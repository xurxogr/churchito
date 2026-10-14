"""Tests for the pure voice tracking decisions."""

from unittest.mock import MagicMock

import pytest

from discord_bot.activity import tracking
from discord_bot.activity.tracking import OpenSession, Placement

FRONT_ID = 101
LOGI_ID = 102
LOBBY_ID = 103
WAR_CATEGORY_ID = 200

CONFIG = {
    "tracked_channels": [
        {"channel": FRONT_ID, "tag": " Front "},
        {"channel": str(LOGI_ID), "tag": "logi"},
        {"channel": None, "tag": "ignored"},
        {"channel": 999, "tag": "  "},
    ],
    "count_muted": False,
}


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
    """Tags are trimmed and lower-cased; rows without channel or tag are dropped."""
    assert tracking.tracked_tags(CONFIG) == {FRONT_ID: "front", LOGI_ID: "logi"}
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
    assert placement == Placement(channel_id=FRONT_ID, channel_name="channel-101", tag="front")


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
    assert counted.tag == "logi"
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


def test_tag_for_channel_through_its_category() -> None:
    """A channel under a tracked category takes its tag; one listed on its own keeps its own."""
    tags = {WAR_CATEGORY_ID: "front", LOGI_ID: "logi"}
    in_category = voice_state(channel_id=LOBBY_ID, category_id=WAR_CATEGORY_ID).channel
    listed = voice_state(channel_id=LOGI_ID, category_id=WAR_CATEGORY_ID).channel
    elsewhere = voice_state(channel_id=LOBBY_ID, category_id=999).channel
    no_category = voice_state(channel_id=LOBBY_ID).channel
    assert tracking.tag_for_channel(channel=in_category, tags=tags) == "front"
    assert tracking.tag_for_channel(channel=listed, tags=tags) == "logi"
    assert tracking.tag_for_channel(channel=elsewhere, tags=tags) is None
    assert tracking.tag_for_channel(channel=no_category, tags=tags) is None


def test_placement_and_presence_through_a_tracked_category() -> None:
    """A member in any channel of a tracked category counts under that channel."""
    tags = tracking.tracked_tags({"tracked_channels": [{"channel": WAR_CATEGORY_ID, "tag": "War"}]})
    voice = voice_state(channel_id=LOBBY_ID, category_id=WAR_CATEGORY_ID)
    placement = tracking.placement_for(voice=voice, tags=tags, count_muted=True)
    assert placement == Placement(channel_id=LOBBY_ID, channel_name="channel-103", tag="war")
    assert tracking.is_in_tracked_channel(voice, tags)
    assert not tracking.is_in_tracked_channel(voice_state(channel_id=LOBBY_ID), tags)


def test_matches() -> None:
    """Only an open session on the same channel and tag matches a placement."""
    open_session = OpenSession(session_id=1, channel_id=FRONT_ID, tag="front")
    same = Placement(channel_id=FRONT_ID, channel_name="x", tag="front")
    other = Placement(channel_id=LOGI_ID, channel_name="y", tag="logi")
    assert tracking.matches(open_session, same)
    assert not tracking.matches(open_session, other)
    assert not tracking.matches(open_session, None)
    assert not tracking.matches(None, same)
    assert tracking.matches(None, None)
