"""Tests for ActivityCog: voice events, war events, resync, flush and lifecycle."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from discord_bot.activity.cog import ActivityCog, setup, teardown
from discord_bot.activity.config import ACTIVITY_CONFIG_SCHEMA, COG_NAME
from discord_bot.activity.enums import ConfigKey, RoleRemoval
from discord_bot.activity.role_sync import ROLE_GRANT_REASON, ROLE_STEP_REASON
from discord_bot.activity.service import ActivityService
from discord_bot.activity.tracking import OpenSession
from discord_bot.common.enums.event_type import EventType
from discord_bot.common.enums.game import GAME_KEY, Game
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.database import DatabaseService
from discord_bot.wars.service import WarService

GUILD_ID = 123456789
USER_ID = 111222333
OTHER_USER_ID = 444555666
FRONT_ID = 1001
LOGI_ID = 1002
LOBBY_ID = 1003
WAR_CATEGORY_ID = 2001
ROLE_ID = 501
RULES = [{"tag": "front", "min_hours": 2, "role": ROLE_ID}]

TAGS = [
    {"tag": "front", "mode": "cumulative"},
    {"tag": "logi", "mode": "cumulative"},
    {"tag": "war", "mode": "cumulative"},
]
TRACKED = [
    {"channel": FRONT_ID, "tag": "front"},
    {"channel": LOGI_ID, "tag": "logi"},
]


async def set_config(db: DatabaseService, *, enabled: bool = True, **values: Any) -> None:
    """Enable the cog for the test guild and store the given option values.

    The tags the tables reference are defined unless the test sets its own.
    """
    tables = {"tracked_channels", "tracked_text_channels", "role_rules"}
    if tables & values.keys() and "tags" not in values:
        values = {"tags": TAGS, **values}
    async with db.session() as session:
        service = ConfigService(session)
        await service.set_cog_enabled(guild_id=GUILD_ID, cog_name=COG_NAME, enabled=enabled)
        if values:
            saved, errors = await service.set_values(
                guild_id=GUILD_ID, cog_name=COG_NAME, values=values
            )
            assert not errors, errors
            assert set(saved) == set(values)
        await session.commit()


async def start_war(db: DatabaseService, *, number: int = 1) -> int:
    """Create an active war for the test guild and return its ID."""
    async with db.session() as session:
        result = await WarService(session).start_war(
            guild_id=GUILD_ID, number=number, faction="Warden", started_by=USER_ID
        )
        await session.commit()
        return result.war.id


async def sessions_of(db: DatabaseService, war_id: int) -> list[dict[str, Any]]:
    """Plain view of the sessions of a war."""
    async with db.session() as session:
        rows = await ActivityService(session).list_sessions(war_id)
        return [
            {
                "user_id": row.user_id,
                "tag": row.tag,
                "channel_id": row.channel_id,
                "open": row.is_open,
            }
            for row in rows
        ]


async def participants_of(db: DatabaseService, war_id: int) -> list[int]:
    """User IDs registered as participants of a war."""
    async with db.session() as session:
        return [row.user_id for row in await ActivityService(session).list_participants(war_id)]


def make_channel(
    channel_id: int, members: list[MagicMock] | None = None, category_id: int | None = None
) -> MagicMock:
    """Voice channel mock."""
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = channel_id
    channel.name = f"voice-{channel_id}"
    channel.members = members or []
    channel.category_id = category_id
    return channel


def voice_state(
    channel: MagicMock | None,
    *,
    self_mute: bool = False,
    self_deaf: bool = False,
    mute: bool = False,
    deaf: bool = False,
) -> MagicMock:
    """Voice state mock."""
    state = MagicMock(spec=discord.VoiceState)
    state.channel = channel
    state.self_mute = self_mute
    state.self_deaf = self_deaf
    state.mute = mute
    state.deaf = deaf
    return state


def make_member(
    guild: MagicMock,
    *,
    user_id: int = USER_ID,
    voice: MagicMock | None = None,
    bot: bool = False,
    playing: str | None = None,
) -> MagicMock:
    """Member mock in the test guild, optionally showing a game."""
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.bot = bot
    member.guild = guild
    member.voice = voice
    member.activities = (discord.Game(name=playing),) if playing else ()
    return member


@pytest.fixture
def mock_discord_bot(test_database: DatabaseService) -> Any:
    """Bot mock with a real in-memory database, a mocked event bus and no guilds."""
    bot: Any = MagicMock()
    bot.database = test_database
    bot.guilds = []
    bot.get_guild = MagicMock(return_value=None)
    bot.is_ready = MagicMock(return_value=False)
    bot.wait_until_ready = AsyncMock()
    bot.event_bus = MagicMock()
    bot.intents = discord.Intents.default()
    bot.intents.presences = True
    return bot


@pytest.fixture
def mock_guild(mock_discord_bot: Any) -> MagicMock:
    """Guild mock with three voice channels, two of them tracked."""
    guild = MagicMock(spec=discord.Guild)
    guild.id = GUILD_ID
    guild.name = "Test Guild"
    guild.voice_channels = [make_channel(FRONT_ID), make_channel(LOGI_ID), make_channel(LOBBY_ID)]
    mock_discord_bot.guilds = [guild]
    mock_discord_bot.get_guild = MagicMock(
        side_effect=lambda guild_id: guild if guild_id == GUILD_ID else None
    )
    return guild


@pytest.fixture
def cog(mock_discord_bot: Any) -> ActivityCog:
    """Cog instance with the schema registered so defaults resolve."""
    schema_service = get_config_schema_service()
    if not schema_service.get_schema(COG_NAME):
        schema_service.register_schema(ACTIVITY_CONFIG_SCHEMA)
    return ActivityCog(mock_discord_bot)


def channel_of(guild: MagicMock, channel_id: int) -> MagicMock:
    """Voice channel mock of the guild fixture by ID."""
    return next(channel for channel in guild.voice_channels if channel.id == channel_id)


# ===== VOICE EVENTS =====


@pytest.mark.asyncio
async def test_join_tracked_channel_opens_session_and_registers_participant(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Joining a tagged channel during a war opens a session under its tag."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)

    await cog.on_voice_state_update(
        member, voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    sessions = await sessions_of(test_database, war_id)
    assert sessions == [{"user_id": USER_ID, "tag": "front", "channel_id": FRONT_ID, "open": True}]
    assert await participants_of(test_database, war_id) == [USER_ID]
    assert list(cog._open[GUILD_ID][USER_ID]) == ["front"]


@pytest.mark.asyncio
async def test_leave_closes_session(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Leaving voice closes the open session and forgets it."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front = voice_state(channel_of(mock_guild, FRONT_ID))

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, voice_state(None))

    sessions = await sessions_of(test_database, war_id)
    assert [row["open"] for row in sessions] == [False]
    assert USER_ID not in cog._open[GUILD_ID]


@pytest.mark.asyncio
async def test_move_between_tags_closes_and_reopens(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Moving to a channel with another tag ends one session and starts another."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front = voice_state(channel_of(mock_guild, FRONT_ID))
    logi = voice_state(channel_of(mock_guild, LOGI_ID))

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, logi)

    sessions = await sessions_of(test_database, war_id)
    assert [(row["tag"], row["open"]) for row in sessions] == [("front", False), ("logi", True)]


@pytest.mark.asyncio
async def test_move_to_untracked_channel_closes_session(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Moving to a channel without a tag stops counting."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front = voice_state(channel_of(mock_guild, FRONT_ID))
    lobby = voice_state(channel_of(mock_guild, LOBBY_ID))

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, lobby)

    sessions = await sessions_of(test_database, war_id)
    assert [row["open"] for row in sessions] == [False]


@pytest.mark.asyncio
async def test_mute_pauses_and_unmute_resumes_when_option_off(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """With count_muted off, muting closes the session and unmuting reopens it."""
    await set_config(test_database, tracked_channels=TRACKED, count_muted=False)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front_channel = channel_of(mock_guild, FRONT_ID)
    front = voice_state(front_channel)
    muted = voice_state(front_channel, self_mute=True)

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, muted)
    assert USER_ID not in cog._open[GUILD_ID]
    await cog.on_voice_state_update(member, muted, front)

    sessions = await sessions_of(test_database, war_id)
    assert [row["open"] for row in sessions] == [False, True]


@pytest.mark.asyncio
async def test_mute_does_not_pause_by_default(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """By default a member who hears but does not speak keeps counting."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front_channel = channel_of(mock_guild, FRONT_ID)
    front = voice_state(front_channel)

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, voice_state(front_channel, self_mute=True))

    sessions = await sessions_of(test_database, war_id)
    assert [row["open"] for row in sessions] == [True]


@pytest.mark.asyncio
async def test_deafened_join_registers_participant_without_session(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """A deafened member joining is a participant but is never counted."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)

    await cog.on_voice_state_update(
        member, voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID), deaf=True)
    )

    assert await sessions_of(test_database, war_id) == []
    assert await participants_of(test_database, war_id) == [USER_ID]


@pytest.mark.asyncio
async def test_deafening_closes_session_even_when_muted_count(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Deafening stops the count regardless of the muted option."""
    await set_config(test_database, tracked_channels=TRACKED, count_muted=True)
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front_channel = channel_of(mock_guild, FRONT_ID)
    front = voice_state(front_channel)

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, voice_state(front_channel, self_deaf=True))

    sessions = await sessions_of(test_database, war_id)
    assert [row["open"] for row in sessions] == [False]


@pytest.mark.asyncio
async def test_voice_event_ignored_without_war_or_cog_or_for_bots(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Nothing is recorded for bots, with the cog disabled, or without an active war."""
    front = voice_state(channel_of(mock_guild, FRONT_ID))

    await set_config(test_database, tracked_channels=TRACKED)
    await cog.on_voice_state_update(make_member(mock_guild), voice_state(None), front)
    assert cog._open == {}

    war_id = await start_war(test_database)
    await cog.on_voice_state_update(make_member(mock_guild, bot=True), voice_state(None), front)
    assert await sessions_of(test_database, war_id) == []

    await set_config(test_database, enabled=False)
    cog._config_cache.invalidate(GUILD_ID)
    await cog.on_voice_state_update(make_member(mock_guild), voice_state(None), front)
    assert await sessions_of(test_database, war_id) == []


@pytest.mark.asyncio
async def test_voice_event_outside_tracked_channels_is_ignored(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Moving between untracked channels touches nothing."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    lobby = voice_state(channel_of(mock_guild, LOBBY_ID))

    await cog.on_voice_state_update(make_member(mock_guild), voice_state(None), lobby)

    assert await participants_of(test_database, war_id) == []
    assert cog._open == {}


@pytest.mark.asyncio
async def test_join_channel_of_tracked_category_opens_session(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Any voice channel under a tracked category counts under the category's tag."""
    await set_config(test_database, tracked_channels=[{"channel": WAR_CATEGORY_ID, "tag": "war"}])
    war_id = await start_war(test_database)
    lobby = channel_of(mock_guild, LOBBY_ID)
    lobby.category_id = WAR_CATEGORY_ID

    await cog.on_voice_state_update(make_member(mock_guild), voice_state(None), voice_state(lobby))

    sessions = await sessions_of(test_database, war_id)
    assert sessions == [{"user_id": USER_ID, "tag": "war", "channel_id": LOBBY_ID, "open": True}]


@pytest.mark.asyncio
async def test_channel_moved_into_tracked_category_starts_counting(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Dragging an occupied voice channel into a tracked category opens sessions."""
    await set_config(test_database, tracked_channels=[{"channel": WAR_CATEGORY_ID, "tag": "war"}])
    war_id = await start_war(test_database)
    before = make_channel(LOBBY_ID)
    after = channel_of(mock_guild, LOBBY_ID)
    after.guild = mock_guild
    after.category_id = WAR_CATEGORY_ID
    after.members = [make_member(mock_guild, voice=voice_state(after))]

    await cog.on_guild_channel_update(before, after)

    sessions = await sessions_of(test_database, war_id)
    assert sessions == [{"user_id": USER_ID, "tag": "war", "channel_id": LOBBY_ID, "open": True}]


@pytest.mark.asyncio
async def test_channel_update_without_category_move_does_not_resync(
    cog: ActivityCog, mock_guild: MagicMock
) -> None:
    """Renames, empty channels and text channels leave the sessions alone."""
    occupied = make_channel(LOBBY_ID, members=[make_member(mock_guild)])
    moved_empty = make_channel(LOBBY_ID, category_id=WAR_CATEGORY_ID)
    text_channel = MagicMock(spec=discord.TextChannel)
    with patch.object(cog, "_resync_guild", AsyncMock()) as resync:
        await cog.on_guild_channel_update(make_channel(LOBBY_ID), occupied)
        await cog.on_guild_channel_update(make_channel(LOBBY_ID), moved_empty)
        await cog.on_guild_channel_update(text_channel, text_channel)
    resync.assert_not_awaited()


# ===== MEMBERS PLAYING ANOTHER GAME =====


@pytest.mark.asyncio
async def test_join_while_playing_another_game_does_not_count(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Like a deafened member: a participant, but no session."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    member = make_member(mock_guild, playing="Counter-Strike 2")

    await cog.on_voice_state_update(
        member, voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    assert await sessions_of(test_database, war_id) == []
    assert await participants_of(test_database, war_id) == [USER_ID]


@pytest.mark.asyncio
async def test_presence_change_pauses_and_resumes(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Starting another game closes the session; going back to Foxhole opens a new one."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    front = voice_state(channel_of(mock_guild, FRONT_ID))
    idle = make_member(mock_guild, voice=front)
    other = make_member(mock_guild, voice=front, playing="Counter-Strike 2")
    foxhole = make_member(mock_guild, voice=front, playing="Foxhole")

    await cog.on_voice_state_update(idle, voice_state(None), front)
    await cog.on_presence_update(idle, other)
    assert USER_ID not in cog._open[GUILD_ID]
    await cog.on_presence_update(other, foxhole)

    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False, True]


@pytest.mark.asyncio
async def test_presence_change_ignored_when_nothing_relevant_changes(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Same games, no voice, bots, opted-in guilds and untracked channels touch nothing."""
    await set_config(test_database, tracked_channels=TRACKED)
    await start_war(test_database)
    front = voice_state(channel_of(mock_guild, FRONT_ID))
    lobby = voice_state(channel_of(mock_guild, LOBBY_ID))
    with patch.object(cog, "_update_member", AsyncMock()) as update:
        await cog.on_presence_update(
            make_member(mock_guild, voice=front, playing="CS"),
            make_member(mock_guild, voice=front, playing="CS"),
        )
        await cog.on_presence_update(make_member(mock_guild), make_member(mock_guild, playing="CS"))
        await cog.on_presence_update(
            make_member(mock_guild, voice=front, bot=True),
            make_member(mock_guild, voice=front, bot=True, playing="CS"),
        )
        await cog.on_presence_update(
            make_member(mock_guild, voice=lobby), make_member(mock_guild, voice=lobby, playing="CS")
        )
        await set_config(test_database, tracked_channels=TRACKED, count_other_games=True)
        cog._config_cache.invalidate(GUILD_ID)
        await cog.on_presence_update(
            make_member(mock_guild, voice=front), make_member(mock_guild, voice=front, playing="CS")
        )
    update.assert_not_awaited()


@pytest.mark.asyncio
async def test_presence_change_ignored_without_cog_or_war(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Disabled cog and no active war skip the evaluation."""
    front = voice_state(channel_of(mock_guild, FRONT_ID))
    before = make_member(mock_guild, voice=front)
    after = make_member(mock_guild, voice=front, playing="CS")
    with patch.object(cog, "_update_member", AsyncMock()) as update:
        await set_config(test_database, enabled=False, tracked_channels=TRACKED)
        await cog.on_presence_update(before, after)
        await set_config(test_database, tracked_channels=TRACKED)
        cog._config_cache.invalidate(GUILD_ID)
        await cog.on_presence_update(before, after)
    update.assert_not_awaited()


@pytest.mark.asyncio
async def test_other_games_count_when_opted_in_without_game_or_without_intent(
    cog: ActivityCog,
    mock_guild: MagicMock,
    mock_discord_bot: Any,
    test_database: DatabaseService,
) -> None:
    """The check only applies with the option off, a game set and the presence intent."""
    await start_war(test_database)
    config = {ConfigKey.COUNT_OTHER_GAMES: False}

    assert await cog._required_game(guild_id=GUILD_ID, config=config) == Game.FOXHOLE
    assert (
        await cog._required_game(guild_id=GUILD_ID, config={ConfigKey.COUNT_OTHER_GAMES: True})
        is None
    )
    cog._games[GUILD_ID] = Game.NONE
    assert await cog._required_game(guild_id=GUILD_ID, config=config) is None
    await cog.on_config_changed(mock_guild, [GAME_KEY])
    assert GUILD_ID not in cog._games
    mock_discord_bot.intents.presences = False
    assert await cog._required_game(guild_id=GUILD_ID, config=config) is None


def test_option_locked_without_presence_intent(cog: ActivityCog, mock_discord_bot: Any) -> None:
    """Without presences the option cannot work, so the dashboard hides it."""
    assert cog.get_locked_options() == {}
    mock_discord_bot.intents.presences = False
    assert ConfigKey.COUNT_OTHER_GAMES in cog.get_locked_options()


@pytest.mark.asyncio
async def test_resync_skips_members_playing_another_game(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """The guild rescan applies the same check."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    front_channel = channel_of(mock_guild, FRONT_ID)
    front_channel.members = [
        make_member(mock_guild, voice=voice_state(front_channel), playing="CS"),
        make_member(mock_guild, user_id=OTHER_USER_ID, voice=voice_state(front_channel)),
    ]

    await cog._on_war_started({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})

    sessions = await sessions_of(test_database, war_id)
    assert [row["user_id"] for row in sessions] == [OTHER_USER_ID]


# ===== TEXT CHANNELS =====

CHAT_ID = 3001


def text_message(guild: MagicMock, *, user_id: int = USER_ID, channel: Any = None) -> MagicMock:
    """Message from a member in a tracked text channel of the test guild."""
    msg = MagicMock(spec=discord.Message)
    msg.guild = guild
    msg.author = MagicMock(id=user_id, bot=False)
    msg.webhook_id = None
    msg.type = discord.MessageType.default
    msg.channel = channel or MagicMock(spec=discord.TextChannel, id=CHAT_ID)
    return msg


async def text_minutes(db: DatabaseService, war_id: int, tag: str) -> dict[int, int]:
    """Minutes per member under a tag, voice and text together."""
    async with db.session() as session:
        return await ActivityService(session).minutes_by_user(war_id=war_id, tag=tag)


@pytest.mark.asyncio
async def test_message_earns_minutes_once_per_cooldown(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """The first message pays 5 minutes per tag; a second one right after pays nothing."""
    await set_config(
        test_database,
        tracked_text_channels=[
            {"channel": CHAT_ID, "tag": "front"},
            {"channel": CHAT_ID, "tag": "logi"},
        ],
    )
    war_id = await start_war(test_database)

    await cog.on_message(text_message(mock_guild))
    await cog.on_message(text_message(mock_guild))

    assert await text_minutes(test_database, war_id, "front") == {USER_ID: 5}
    assert await text_minutes(test_database, war_id, "logi") == {USER_ID: 5}
    assert await participants_of(test_database, war_id) == [USER_ID]


@pytest.mark.asyncio
async def test_message_pays_again_after_the_cooldown(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Once the cooldown passed the tag pays again; threads count as their channel."""
    await set_config(test_database, tracked_text_channels=[{"channel": CHAT_ID, "tag": "front"}])
    war_id = await start_war(test_database)
    thread = MagicMock(spec=discord.Thread, parent_id=CHAT_ID)

    await cog.on_message(text_message(mock_guild))
    cog._text_credits[GUILD_ID][USER_ID] = {"front": datetime.now(UTC) - timedelta(minutes=6)}
    await cog.on_message(text_message(mock_guild, channel=thread))

    assert await text_minutes(test_database, war_id, "front") == {USER_ID: 10}


@pytest.mark.asyncio
async def test_message_earns_nothing_while_counting_in_voice_under_the_tag(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Voice already counts the member under the tag, so writing adds nothing."""
    await set_config(
        test_database,
        tracked_channels=TRACKED,
        tracked_text_channels=[{"channel": CHAT_ID, "tag": "front"}],
    )
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    await cog.on_voice_state_update(
        member, voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    with patch.object(ActivityService, "add_text_credit", AsyncMock()) as credit:
        await cog.on_message(text_message(mock_guild))

    credit.assert_not_awaited()
    assert war_id


@pytest.mark.asyncio
async def test_messages_ignored_outside_tracked_channels_war_or_cog(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Bots, untracked channels, no war and a disabled cog never credit anything."""
    bot_message = text_message(mock_guild)
    bot_message.author.bot = True
    elsewhere = text_message(mock_guild, channel=MagicMock(spec=discord.TextChannel, id=9))
    with patch.object(cog, "_credit_message", AsyncMock()) as credit:
        await set_config(
            test_database,
            enabled=False,
            tracked_text_channels=[{"channel": CHAT_ID, "tag": "front"}],
        )
        await cog.on_message(text_message(mock_guild))
        await set_config(
            test_database, tracked_text_channels=[{"channel": CHAT_ID, "tag": "front"}]
        )
        cog._config_cache.invalidate(GUILD_ID)
        await cog.on_message(text_message(mock_guild))
        await start_war(test_database)
        await cog.on_message(bot_message)
        await cog.on_message(elsewhere)
    credit.assert_not_awaited()


@pytest.mark.asyncio
async def test_war_end_and_guild_remove_forget_text_cooldowns(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Cooldowns belong to the war and the guild."""
    war_id = await start_war(test_database)
    cog._text_credits[GUILD_ID] = {USER_ID: {"front": datetime.now(UTC)}}
    await cog._on_war_ended({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})
    assert GUILD_ID not in cog._text_credits
    cog._text_credits[GUILD_ID] = {USER_ID: {"front": datetime.now(UTC)}}
    await cog.on_guild_remove(mock_guild)
    assert GUILD_ID not in cog._text_credits


# ===== WAR EVENTS =====


@pytest.mark.asyncio
async def test_war_started_counts_members_already_in_voice(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """When a war starts, members already sitting in tagged channels get sessions."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    front_channel = channel_of(mock_guild, FRONT_ID)
    active = make_member(mock_guild, voice=voice_state(front_channel))
    muted = make_member(
        mock_guild, user_id=OTHER_USER_ID, voice=voice_state(front_channel, self_deaf=True)
    )
    front_channel.members = [active, muted, make_member(mock_guild, user_id=1, bot=True)]
    channel_of(mock_guild, LOBBY_ID).members = [make_member(mock_guild, user_id=2)]

    await cog._on_war_started({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})

    sessions = await sessions_of(test_database, war_id)
    assert sessions == [{"user_id": USER_ID, "tag": "front", "channel_id": FRONT_ID, "open": True}]
    assert sorted(await participants_of(test_database, war_id)) == [USER_ID, OTHER_USER_ID]
    assert cog._war_ids[GUILD_ID] == war_id


@pytest.mark.asyncio
async def test_war_started_for_unknown_guild_is_ignored(cog: ActivityCog) -> None:
    """An event for a guild the bot is not in changes nothing."""
    await cog._on_war_started({"guild_id": 999, "war_id": 1})
    assert cog._war_ids == {}


@pytest.mark.asyncio
async def test_war_ended_closes_every_open_session(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """The end of the war closes sessions in the database and clears memory."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    await cog.on_voice_state_update(
        make_member(mock_guild), voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    await cog._on_war_ended({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})

    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False]
    assert GUILD_ID not in cog._open
    assert GUILD_ID not in cog._war_ids


@pytest.mark.asyncio
async def test_event_subscriptions_follow_cog_lifecycle(
    cog: ActivityCog, mock_discord_bot: Any
) -> None:
    """cog_load subscribes and starts the flush loop; cog_unload undoes both."""
    with (
        patch.object(cog.flush_loop, "start") as start,
        patch.object(cog.flush_loop, "cancel") as cancel,
    ):
        await cog.cog_load()
        await cog.cog_unload()

    subscribed = {
        call.kwargs["event_type"] for call in mock_discord_bot.event_bus.subscribe.call_args_list
    }
    unsubscribed = {
        call.kwargs["event_type"] for call in mock_discord_bot.event_bus.unsubscribe.call_args_list
    }
    assert subscribed == unsubscribed == {EventType.WAR_STARTED, EventType.WAR_ENDED}
    start.assert_called_once()
    cancel.assert_called_once()


# ===== STARTUP AND SHUTDOWN =====


@pytest.mark.asyncio
async def test_start_closes_stale_sessions_and_resyncs_guilds(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """At startup, sessions left open by a crash are closed and voice is rescanned."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    async with test_database.session() as session:
        await ActivityService(session).open_session(
            war_id=war_id,
            user_id=OTHER_USER_ID,
            tag="front",
            channel_id=FRONT_ID,
            channel_name="x",
            started_at=datetime.now(UTC),
        )
        await session.commit()
    front_channel = channel_of(mock_guild, FRONT_ID)
    front_channel.members = [make_member(mock_guild, voice=voice_state(front_channel))]

    await cog._start()
    await cog._start()  # the stale cleanup runs only once

    sessions = await sessions_of(test_database, war_id)
    assert [(row["user_id"], row["open"]) for row in sessions] == [
        (OTHER_USER_ID, False),
        (USER_ID, True),
    ]


@pytest.mark.asyncio
async def test_start_survives_a_failing_guild(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """An error while resyncing one guild is logged, not raised."""
    with patch.object(cog, "_resync_guild", AsyncMock(side_effect=RuntimeError("boom"))):
        await cog._start()


@pytest.mark.asyncio
async def test_on_ready_delegates_to_start(cog: ActivityCog) -> None:
    """on_ready runs the startup recovery."""
    with patch.object(cog, "_start", AsyncMock()) as start:
        await cog.on_ready()
    start.assert_awaited_once()


@pytest.mark.asyncio
async def test_cog_load_starts_when_bot_already_ready(
    cog: ActivityCog, mock_discord_bot: Any
) -> None:
    """Loading the cog on a ready bot recovers state immediately."""
    mock_discord_bot.is_ready.return_value = True
    with patch.object(cog, "_start", AsyncMock()) as start, patch.object(cog.flush_loop, "start"):
        await cog.cog_load()
    start.assert_awaited_once()


@pytest.mark.asyncio
async def test_cog_unload_closes_all_open_sessions(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Unloading the cog closes every open session of every war."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    await cog.on_voice_state_update(
        make_member(mock_guild), voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    await cog.cog_unload()

    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False]
    assert cog._open == {}


# ===== FLUSH =====


@pytest.mark.asyncio
async def test_flush_refreshes_open_sessions_only_for_guilds_with_sessions(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """The flush loop persists minutes of open sessions and survives errors."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    await cog.on_voice_state_update(
        make_member(mock_guild), voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    cog._war_ids[888] = 7  # a guild with a war but nobody in voice is skipped
    with patch(
        "discord_bot.activity.cog.ActivityService.flush_open_sessions", AsyncMock(return_value=1)
    ) as flush:
        await cog.flush_loop.coro(cog)
    flush.assert_awaited_once()
    assert flush.call_args.kwargs["war_id"] == war_id

    cog._war_ids[999] = 42
    cog._open[999] = {USER_ID: {"x": OpenSession(session_id=1, channel_id=1, tag="x")}}
    with patch(
        "discord_bot.activity.cog.ActivityService.flush_open_sessions",
        AsyncMock(side_effect=RuntimeError("db down")),
    ):
        await cog._flush_all()


@pytest.mark.asyncio
async def test_before_flush_waits_for_ready(cog: ActivityCog, mock_discord_bot: Any) -> None:
    """The flush loop waits for the bot before its first run."""
    await cog.before_flush()
    mock_discord_bot.wait_until_ready.assert_awaited_once()


# ===== CONFIG CHANGES =====


@pytest.mark.asyncio
async def test_config_change_retags_members(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Changing the tracked channels closes sessions of dropped channels."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    front_channel = channel_of(mock_guild, FRONT_ID)
    member = make_member(mock_guild, voice=voice_state(front_channel))
    front_channel.members = [member]
    await cog.on_voice_state_update(member, voice_state(None), member.voice)

    await set_config(test_database, tracked_channels=[{"channel": LOGI_ID, "tag": "logi"}])
    await cog.on_config_changed(mock_guild, [ConfigKey.TRACKED_CHANNELS])

    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False]


@pytest.mark.asyncio
async def test_config_change_of_other_keys_does_not_resync(
    cog: ActivityCog, mock_guild: MagicMock
) -> None:
    """Unrelated keys only invalidate the cache."""
    with patch.object(cog, "_resync_guild", AsyncMock()) as resync:
        await cog.on_config_changed(mock_guild, ["something_else"])
    resync.assert_not_awaited()


@pytest.mark.asyncio
async def test_cog_toggled_off_closes_sessions_and_on_rescans(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Disabling stops counting; enabling again picks up members in voice."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    front_channel = channel_of(mock_guild, FRONT_ID)
    member = make_member(mock_guild, voice=voice_state(front_channel))
    front_channel.members = [member]
    await cog.on_voice_state_update(member, voice_state(None), member.voice)

    await set_config(test_database, enabled=False)
    await cog.on_cog_toggled(mock_guild, False)
    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False]

    await set_config(test_database, enabled=True)
    await cog.on_cog_toggled(mock_guild, True)
    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False, True]


@pytest.mark.asyncio
async def test_guild_remove_closes_sessions(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Leaving a guild closes its sessions and forgets its war."""
    await set_config(test_database, tracked_channels=TRACKED)
    war_id = await start_war(test_database)
    await cog.on_voice_state_update(
        make_member(mock_guild), voice_state(None), voice_state(channel_of(mock_guild, FRONT_ID))
    )

    await cog.on_guild_remove(mock_guild)

    assert [row["open"] for row in await sessions_of(test_database, war_id)] == [False]
    assert GUILD_ID not in cog._war_ids
    assert GUILD_ID not in cog._open


@pytest.mark.asyncio
async def test_resync_without_war_and_without_sessions_is_a_noop(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """A guild with no war and nothing open needs no database write."""
    await set_config(test_database, tracked_channels=TRACKED)
    await cog._resync_guild(mock_guild)
    assert cog._open == {}


# ===== EXTENSION =====


@pytest.mark.asyncio
async def test_setup_and_teardown(mock_discord_bot: Any) -> None:
    """The extension registers the schema and adds the cog; teardown unregisters."""
    mock_discord_bot.add_cog = AsyncMock()
    schema_service = get_config_schema_service()

    await setup(mock_discord_bot)
    assert schema_service.get_schema(COG_NAME) is not None
    added = mock_discord_bot.add_cog.call_args.args[0]
    assert isinstance(added, ActivityCog)
    assert added.get_locked_options() == {}

    await teardown(mock_discord_bot)
    assert schema_service.get_schema(COG_NAME) is None
    schema_service.register_schema(ACTIVITY_CONFIG_SCHEMA)


# ===== ACTIVITY ROLES =====


async def add_closed_session(
    db: DatabaseService, *, war_id: int, user_id: int, minutes: int, tag: str = "front"
) -> None:
    """Store a finished session worth the given minutes."""
    started = datetime.now(UTC) - timedelta(minutes=minutes)
    async with db.session() as session:
        service = ActivityService(session)
        opened = await service.open_session(
            war_id=war_id,
            user_id=user_id,
            tag=tag,
            channel_id=FRONT_ID,
            channel_name="x",
            started_at=started,
        )
        await service.close_session(session_id=opened.id, ended_at=datetime.now(UTC))
        await session.commit()


@pytest.fixture
def role(mock_guild: MagicMock) -> MagicMock:
    """Manageable role resolved by the guild fixture."""
    role = MagicMock(spec=discord.Role)
    role.id = ROLE_ID
    role.name = "Veteran"
    role.members = []
    mock_guild.get_role = MagicMock(
        side_effect=lambda role_id: role if role_id == ROLE_ID else None
    )
    return role


def guild_member(guild: MagicMock, user_id: int) -> MagicMock:
    """Member without roles, resolvable through guild.get_member."""
    member = make_member(guild, user_id=user_id)
    member.display_name = f"member-{user_id}"
    member.roles = []
    member.add_roles = AsyncMock()
    member.remove_roles = AsyncMock()
    return member


@pytest.mark.asyncio
async def test_flush_grants_roles_to_members_reaching_hours(
    cog: ActivityCog, mock_guild: MagicMock, role: MagicMock, test_database: DatabaseService
) -> None:
    """After the flush, members with enough minutes get the rule's role."""
    await set_config(test_database, tracked_channels=TRACKED, role_rules=RULES)
    war_id = await start_war(test_database)
    await add_closed_session(test_database, war_id=war_id, user_id=USER_ID, minutes=120)
    await add_closed_session(test_database, war_id=war_id, user_id=OTHER_USER_ID, minutes=119)
    veteran = guild_member(mock_guild, USER_ID)
    rookie = guild_member(mock_guild, OTHER_USER_ID)
    mock_guild.get_member = MagicMock(
        side_effect=lambda user_id: {USER_ID: veteran, OTHER_USER_ID: rookie}.get(user_id)
    )
    cog._war_ids[GUILD_ID] = war_id

    await cog._flush_all()

    veteran.add_roles.assert_awaited_once()
    rookie.add_roles.assert_not_awaited()


@pytest.mark.asyncio
async def test_rule_with_tag_counts_only_that_tag(
    cog: ActivityCog, mock_guild: MagicMock, role: MagicMock, test_database: DatabaseService
) -> None:
    """A tagged rule ignores minutes of other tags; a missing role is skipped."""
    rules = [
        {"tag": "logi", "min_hours": 1, "role": ROLE_ID},
        {"tag": "front", "min_hours": 1, "role": 999},
    ]
    await set_config(test_database, tracked_channels=TRACKED, role_rules=rules)
    war_id = await start_war(test_database)
    await add_closed_session(test_database, war_id=war_id, user_id=USER_ID, minutes=90, tag="front")
    await add_closed_session(
        test_database, war_id=war_id, user_id=OTHER_USER_ID, minutes=60, tag="logi"
    )
    front_only = guild_member(mock_guild, USER_ID)
    logi = guild_member(mock_guild, OTHER_USER_ID)
    mock_guild.get_member = MagicMock(
        side_effect=lambda user_id: {USER_ID: front_only, OTHER_USER_ID: logi}.get(user_id)
    )

    await cog._apply_role_rules(guild=mock_guild, war_id=war_id)

    front_only.add_roles.assert_not_awaited()
    logi.add_roles.assert_awaited_once()


@pytest.mark.asyncio
async def test_ladder_grants_the_top_step_and_takes_the_lower_one(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Soldier at 1 hour, veteran at 2: a member with 2 hours ends up only veteran."""
    soldier = MagicMock(spec=discord.Role, id=601)
    soldier.name = "Soldier"
    veteran = MagicMock(spec=discord.Role, id=602)
    veteran.name = "Veteran"
    mock_guild.get_role = MagicMock(
        side_effect=lambda role_id: {601: soldier, 602: veteran}.get(role_id)
    )
    await set_config(
        test_database,
        tags=[{"tag": "front", "mode": "ladder"}],
        tracked_channels=[{"channel": FRONT_ID, "tag": "front"}],
        role_rules=[
            {"tag": "front", "min_hours": 1, "role": 601},
            {"tag": "front", "min_hours": 2, "role": 602},
        ],
    )
    war_id = await start_war(test_database)
    await add_closed_session(test_database, war_id=war_id, user_id=USER_ID, minutes=150)
    member = guild_member(mock_guild, USER_ID)
    member.roles = [soldier]
    mock_guild.get_member = MagicMock(side_effect=lambda user_id: {USER_ID: member}.get(user_id))

    await cog._apply_role_rules(guild=mock_guild, war_id=war_id)

    member.add_roles.assert_awaited_once_with(veteran, reason=ROLE_GRANT_REASON)
    member.remove_roles.assert_awaited_once_with(soldier, reason=ROLE_STEP_REASON)


@pytest.mark.asyncio
async def test_ladder_skips_a_deleted_role(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """A step whose role no longer exists is neither granted nor revoked."""
    mock_guild.get_role = MagicMock(return_value=None)
    await set_config(
        test_database,
        tags=[{"tag": "front", "mode": "ladder"}],
        tracked_channels=[{"channel": FRONT_ID, "tag": "front"}],
        role_rules=[
            {"tag": "front", "min_hours": 1, "role": 601},
            {"tag": "front", "min_hours": 2, "role": 602},
        ],
    )
    war_id = await start_war(test_database)
    await add_closed_session(test_database, war_id=war_id, user_id=USER_ID, minutes=150)

    with patch("discord_bot.activity.cog.role_sync.revoke_role", AsyncMock()) as revoke:
        await cog._apply_role_rules(guild=mock_guild, war_id=war_id)

    revoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_channel_and_category_count_under_every_tag(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """A channel repeated with two tags inside a tagged category opens three sessions."""
    await set_config(
        test_database,
        tracked_channels=[
            {"channel": FRONT_ID, "tag": "front"},
            {"channel": FRONT_ID, "tag": "logi"},
            {"channel": WAR_CATEGORY_ID, "tag": "war"},
        ],
    )
    war_id = await start_war(test_database)
    front = channel_of(mock_guild, FRONT_ID)
    front.category_id = WAR_CATEGORY_ID
    member = make_member(mock_guild)

    await cog.on_voice_state_update(member, voice_state(None), voice_state(front))

    assert sorted(row["tag"] for row in await sessions_of(test_database, war_id)) == [
        "front",
        "logi",
        "war",
    ]
    assert sorted(cog._open[GUILD_ID][USER_ID]) == ["front", "logi", "war"]


@pytest.mark.asyncio
async def test_moving_keeps_shared_tag_sessions_per_channel(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Moving to another channel closes the old sessions and opens the new channel's tags."""
    await set_config(
        test_database,
        tracked_channels=[
            {"channel": FRONT_ID, "tag": "front"},
            {"channel": FRONT_ID, "tag": "war"},
            {"channel": LOGI_ID, "tag": "war"},
        ],
    )
    war_id = await start_war(test_database)
    member = make_member(mock_guild)
    front = voice_state(channel_of(mock_guild, FRONT_ID))
    logi = voice_state(channel_of(mock_guild, LOGI_ID))

    await cog.on_voice_state_update(member, voice_state(None), front)
    await cog.on_voice_state_update(member, front, logi)
    await cog.on_voice_state_update(member, logi, voice_state(None))

    sessions = await sessions_of(test_database, war_id)
    assert sorted((row["tag"], row["channel_id"]) for row in sessions) == [
        ("front", FRONT_ID),
        ("war", FRONT_ID),
        ("war", LOGI_ID),
    ]
    assert not any(row["open"] for row in sessions)
    assert USER_ID not in cog._open[GUILD_ID]


@pytest.mark.asyncio
async def test_unknown_tags_are_rejected_on_save(test_database: DatabaseService) -> None:
    """The schema checks the tables against each other through the config service."""
    schema_service = get_config_schema_service()
    if not schema_service.get_schema(COG_NAME):
        schema_service.register_schema(ACTIVITY_CONFIG_SCHEMA)
    async with test_database.session() as session:
        saved, errors = await ConfigService(session).set_values(
            guild_id=GUILD_ID,
            cog_name=COG_NAME,
            values={"tracked_channels": [{"channel": FRONT_ID, "tag": "nowhere"}]},
        )

    assert saved == []
    assert "Tag 'nowhere'" in errors["tracked_channels"]


@pytest.mark.asyncio
async def test_apply_role_rules_without_rules_is_a_noop(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """No rules means no database read and no role change."""
    await set_config(test_database, tracked_channels=TRACKED)
    with patch("discord_bot.activity.cog.role_sync.grant_role", AsyncMock()) as grant:
        await cog._apply_role_rules(guild=mock_guild, war_id=1)
    grant.assert_not_awaited()


@pytest.mark.asyncio
async def test_war_start_takes_roles_back_when_configured(
    cog: ActivityCog, mock_guild: MagicMock, role: MagicMock, test_database: DatabaseService
) -> None:
    """With removal on war start, every holder loses the role before counting begins."""
    await set_config(
        test_database,
        tracked_channels=TRACKED,
        role_rules=RULES,
        role_removal=RoleRemoval.WAR_START,
    )
    war_id = await start_war(test_database)
    holder = guild_member(mock_guild, USER_ID)
    holder.roles = [role]
    role.members = [holder]

    await cog._on_war_started({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})

    holder.remove_roles.assert_awaited_once()


@pytest.mark.asyncio
async def test_war_start_keeps_roles_when_removal_is_elsewhere(
    cog: ActivityCog, mock_guild: MagicMock, role: MagicMock, test_database: DatabaseService
) -> None:
    """With removal at war end or never, a war start leaves holders alone."""
    await set_config(
        test_database, tracked_channels=TRACKED, role_rules=RULES, role_removal=RoleRemoval.NEVER
    )
    war_id = await start_war(test_database)
    holder = guild_member(mock_guild, USER_ID)
    role.members = [holder]

    await cog._on_war_started({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})

    holder.remove_roles.assert_not_awaited()


@pytest.mark.asyncio
async def test_war_end_takes_roles_back_or_grants_a_last_time(
    cog: ActivityCog, mock_guild: MagicMock, role: MagicMock, test_database: DatabaseService
) -> None:
    """At war end the roles are removed when configured, otherwise evaluated once more."""
    await set_config(
        test_database,
        tracked_channels=TRACKED,
        role_rules=RULES,
        role_removal=RoleRemoval.WAR_END,
    )
    war_id = await start_war(test_database)
    await add_closed_session(test_database, war_id=war_id, user_id=USER_ID, minutes=120)
    veteran = guild_member(mock_guild, USER_ID)
    veteran.roles = [role]
    role.members = [veteran]
    mock_guild.get_member = MagicMock(return_value=veteran)

    await cog._on_war_ended({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})
    veteran.remove_roles.assert_awaited_once()
    veteran.add_roles.assert_not_awaited()

    await set_config(test_database, role_removal=RoleRemoval.NEVER)
    cog._config_cache.invalidate(GUILD_ID)
    veteran.roles = []
    await cog._on_war_ended({"guild_id": GUILD_ID, "war_id": war_id, "name": "War 1"})
    veteran.add_roles.assert_awaited_once()


@pytest.mark.asyncio
async def test_war_end_for_unknown_or_disabled_guild_skips_roles(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Without the guild, or with the cog disabled, no role work happens."""
    with patch.object(cog, "_apply_role_rules", AsyncMock()) as apply:
        await cog._on_war_ended({"guild_id": 999, "war_id": 1, "name": "x"})
        await set_config(test_database, enabled=False)
        await cog._on_war_ended({"guild_id": GUILD_ID, "war_id": 1, "name": "x"})
    apply.assert_not_awaited()


@pytest.mark.asyncio
async def test_take_roles_back_skips_deleted_roles(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """A rule pointing to a deleted role is ignored when taking roles back."""
    await set_config(
        test_database,
        tracked_channels=TRACKED,
        role_rules=[{"tag": "front", "min_hours": 1, "role": 999}],
        role_removal=RoleRemoval.WAR_END,
    )
    mock_guild.get_role = MagicMock(return_value=None)

    assert await cog._take_roles_back(guild=mock_guild, moment=RoleRemoval.WAR_END) is True


@pytest.mark.asyncio
async def test_role_rules_change_reevaluates(
    cog: ActivityCog, mock_guild: MagicMock, role: MagicMock, test_database: DatabaseService
) -> None:
    """Editing the rules applies them immediately to the active war."""
    await set_config(test_database, tracked_channels=TRACKED, role_rules=RULES)
    war_id = await start_war(test_database)
    with patch.object(cog, "_apply_role_rules", AsyncMock()) as apply:
        await cog.on_config_changed(mock_guild, [ConfigKey.ROLE_RULES])
    apply.assert_awaited_once_with(guild=mock_guild, war_id=war_id)


@pytest.mark.asyncio
async def test_role_rules_change_without_war_does_nothing(
    cog: ActivityCog, mock_guild: MagicMock, test_database: DatabaseService
) -> None:
    """Without an active war there is nothing to evaluate."""
    await set_config(test_database, tracked_channels=TRACKED, role_rules=RULES)
    with patch.object(cog, "_apply_role_rules", AsyncMock()) as apply:
        await cog.on_config_changed(mock_guild, [ConfigKey.ROLE_RULES])
    apply.assert_not_awaited()
