"""Tests for WarsCog: registration, permissions, start/end/status and events."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest
from sqlalchemy import select

from discord_bot.common.enums.event_type import EventType
from discord_bot.common.enums.faction import Faction
from discord_bot.common.enums.game import BOT_COG_NAME, GAME_KEY, Game
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.database import DatabaseService
from discord_bot.common.utils.time import ensure_utc
from discord_bot.wars import notifications
from discord_bot.wars.cog import WarsCog, setup, teardown
from discord_bot.wars.config import COG_NAME, WARS_CONFIG_SCHEMA, ConfigKey
from discord_bot.wars.handlers import common
from discord_bot.wars.models import War

GUILD_ID = 123456789
MANAGER_ROLE_ID = 100
MEMBER_ID = 111222333
CHANNEL_ID = 555
WARDEN = Faction.WARDEN.value
COLONIAL = Faction.COLONIAL.value


async def set_config(db: DatabaseService, *, enabled: bool = True, **values: Any) -> None:
    """Enable the cog for the test guild and store the given option values."""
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


async def set_game(db: DatabaseService, game: Game) -> None:
    """Store the game the test guild plays."""
    async with db.session() as session:
        await ConfigService(session).set_value(
            guild_id=GUILD_ID, cog_name=BOT_COG_NAME, key=GAME_KEY, value=game.value
        )
        await session.commit()


async def fetch_wars(db: DatabaseService) -> list[War]:
    """Every war stored for the test guild."""
    async with db.session() as session:
        result = await session.execute(select(War).where(War.guild_id == GUILD_ID))
        return list(result.scalars().all())


@pytest.fixture
def mock_discord_bot(test_database: DatabaseService) -> Any:
    """Bot mock with a real in-memory database and a mocked tree / event bus."""
    bot: Any = MagicMock()
    bot.database = test_database
    bot.guilds = []
    bot.get_guild = MagicMock(return_value=None)
    bot.get_cog = MagicMock(return_value=None)
    bot.tree = MagicMock()
    bot.tree.add_command = MagicMock()
    bot.tree.get_command = MagicMock(return_value=None)
    bot.tree.remove_command = MagicMock()
    bot.tree.sync = AsyncMock()
    bot.event_bus = MagicMock()
    bot.event_bus.emit = MagicMock()
    return bot


@pytest.fixture
def wars_cog(mock_discord_bot: Any) -> WarsCog:
    """Cog instance with the schema registered so defaults resolve."""
    schema_service = get_config_schema_service()
    if not schema_service.get_schema(COG_NAME):
        schema_service.register_schema(WARS_CONFIG_SCHEMA)
    return WarsCog(mock_discord_bot)


@pytest.fixture
def mock_channel() -> MagicMock:
    """Text channel mock accepting sends."""
    channel = MagicMock(spec=discord.TextChannel)
    channel.id = CHANNEL_ID
    channel.send = AsyncMock()
    return channel


@pytest.fixture
def mock_guild(mock_channel: MagicMock) -> MagicMock:
    """Guild mock resolving the notification channel."""
    guild = MagicMock(spec=discord.Guild)
    guild.id = GUILD_ID
    guild.name = "Test Guild"
    guild.get_member = MagicMock(return_value=None)
    guild.get_role = MagicMock(return_value=None)
    guild.get_channel = MagicMock(return_value=mock_channel)
    return guild


@pytest.fixture
def manager_role() -> MagicMock:
    """Role allowed to manage wars."""
    role = MagicMock(spec=discord.Role)
    role.id = MANAGER_ROLE_ID
    return role


@pytest.fixture
def mock_member(mock_guild: MagicMock, manager_role: MagicMock) -> MagicMock:
    """Member holding the manager role."""
    member = MagicMock(spec=discord.Member)
    member.id = MEMBER_ID
    member.display_name = "TestUser"
    member.mention = f"<@{MEMBER_ID}>"
    member.guild = mock_guild
    member.roles = [manager_role]
    return member


@pytest.fixture
def mock_interaction(mock_guild: MagicMock, mock_member: MagicMock) -> MagicMock:
    """Interaction from the manager in the test guild."""
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild = mock_guild
    interaction.user = mock_member
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    return interaction


def sent_text(interaction: MagicMock) -> str:
    """The text of the single ephemeral answer."""
    interaction.response.send_message.assert_called_once()
    args, kwargs = interaction.response.send_message.call_args
    assert kwargs.get("ephemeral") is True
    return str(args[0])


# ===== REGISTRATION =====


class TestRegisterGuildCommands:
    """The command group follows the configured name."""

    async def test_not_registered_when_disabled(
        self, wars_cog: WarsCog, mock_guild: MagicMock, test_database: DatabaseService
    ) -> None:
        """A disabled cog adds nothing to the tree."""
        await set_config(test_database, enabled=False)

        await wars_cog._register_guild_commands(mock_guild)

        wars_cog.bot.tree.add_command.assert_not_called()
        assert GUILD_ID not in wars_cog._registered_commands

    async def test_registers_default_group(
        self, wars_cog: WarsCog, mock_guild: MagicMock, test_database: DatabaseService
    ) -> None:
        """The group is called 'war' by default and has the three subcommands."""
        await set_config(test_database)

        await wars_cog._register_guild_commands(mock_guild)

        group = wars_cog.bot.tree.add_command.call_args[0][0]
        assert group.name == "war"
        assert {command.name for command in group.commands} == {"start", "end", "status"}
        assert wars_cog._registered_commands[GUILD_ID] == {ConfigKey.COMMAND_NAME: "war"}

    async def test_registers_configured_name(
        self, wars_cog: WarsCog, mock_guild: MagicMock, test_database: DatabaseService
    ) -> None:
        """The dashboard can rename the group."""
        await set_config(test_database, command_name="guerra")

        await wars_cog._register_guild_commands(mock_guild)

        group = wars_cog.bot.tree.add_command.call_args[0][0]
        assert group.name == "guerra"

    async def test_rename_replaces_old_group(
        self, wars_cog: WarsCog, mock_guild: MagicMock, test_database: DatabaseService
    ) -> None:
        """Changing the name removes the previous group before adding the new one."""
        await set_config(test_database)
        await wars_cog._register_guild_commands(mock_guild)
        await set_config(test_database, command_name="guerra")
        wars_cog._config_cache.invalidate(GUILD_ID)

        await wars_cog._register_guild_commands(mock_guild)

        wars_cog.bot.tree.remove_command.assert_called_once_with("war", guild=mock_guild)
        assert wars_cog._registered_commands[GUILD_ID] == {ConfigKey.COMMAND_NAME: "guerra"}

    async def test_same_name_is_a_no_op(
        self, wars_cog: WarsCog, mock_guild: MagicMock, test_database: DatabaseService
    ) -> None:
        """Re-registering with the same name does not touch the tree again."""
        await set_config(test_database)
        await wars_cog._register_guild_commands(mock_guild)

        await wars_cog._register_guild_commands(mock_guild)

        assert wars_cog.bot.tree.add_command.call_count == 1

    async def test_command_name_and_game_are_registration_keys(self) -> None:
        """Saving a new command name or game from the dashboard re-registers the commands."""
        assert WarsCog.command_registration_keys == frozenset({ConfigKey.COMMAND_NAME, GAME_KEY})

    async def test_game_change_rebuilds_the_group(
        self, wars_cog: WarsCog, mock_guild: MagicMock, test_database: DatabaseService
    ) -> None:
        """Same name, new game: the group is replaced so the winner choices follow."""
        await set_config(test_database)
        await wars_cog._register_guild_commands(mock_guild)
        await set_game(test_database, Game.ANVIL)

        await wars_cog._register_guild_commands(mock_guild)

        wars_cog.bot.tree.remove_command.assert_called_once_with("war", guild=mock_guild)
        assert wars_cog.bot.tree.add_command.call_count == 2
        assert wars_cog._registered_games[GUILD_ID] == Game.ANVIL

    async def test_subcommands_delegate_to_handlers(
        self,
        wars_cog: WarsCog,
        mock_guild: MagicMock,
        mock_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Each registered subcommand calls the matching cog handler."""
        await set_config(test_database)
        await wars_cog._register_guild_commands(mock_guild)
        group = wars_cog.bot.tree.add_command.call_args[0][0]
        commands = {command.name: command for command in group.commands}

        with (
            patch.object(wars_cog, "_handle_start", new=AsyncMock()) as start,
            patch.object(wars_cog, "_handle_end", new=AsyncMock()) as end,
            patch.object(wars_cog, "_handle_status", new=AsyncMock()) as status,
        ):
            await commands["start"].callback(mock_interaction, 120, "Warden", "2026-10-01")
            await commands["end"].callback(mock_interaction, "Warden", None)
            await commands["status"].callback(mock_interaction)

        start.assert_awaited_once_with(
            interaction=mock_interaction, number=120, faction="Warden", date="2026-10-01"
        )
        end.assert_awaited_once_with(
            interaction=mock_interaction, winner_faction="Warden", date=None
        )
        status.assert_awaited_once_with(interaction=mock_interaction)

    @pytest.mark.parametrize("game", [Game.FOXHOLE, Game.ANVIL])
    async def test_start_and_end_offer_the_factions_as_choices(
        self,
        wars_cog: WarsCog,
        mock_guild: MagicMock,
        test_database: DatabaseService,
        game: Game,
    ) -> None:
        """The winner argument is a required choice between the guild's game factions."""
        await set_config(test_database)
        await set_game(test_database, game)
        await wars_cog._register_guild_commands(mock_guild)
        group = wars_cog.bot.tree.add_command.call_args[0][0]
        commands = {command.name: command for command in group.commands}
        winner = commands["end"].parameters[0]

        assert winner.name == "winner"
        assert winner.required is True
        assert [choice.value for choice in winner.choices] == [
            f.value for f in Faction.for_game(game)
        ]
        assert [p.name for p in commands["start"].parameters] == ["number", "faction", "date"]
        assert [p.required for p in commands["start"].parameters] == [True, True, False]
        assert [choice.value for choice in commands["start"].parameters[1].choices] == [
            f.value for f in Faction.for_game(game)
        ]


# ===== AUTHORIZATION =====


class TestAuthorization:
    """Start/end are gated by the configured roles; status is open."""

    async def test_rejects_outside_guild(
        self, wars_cog: WarsCog, mock_interaction: MagicMock
    ) -> None:
        """DMs are answered with the guild-only text."""
        mock_interaction.guild = None

        await wars_cog._handle_status(interaction=mock_interaction)

        assert sent_text(mock_interaction) == common.GUILD_ONLY_TEXT

    async def test_rejects_when_disabled(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """A disabled cog answers the not-enabled text."""
        await set_config(test_database, enabled=False)

        await wars_cog._handle_status(interaction=mock_interaction)

        assert sent_text(mock_interaction) == common.NOT_ENABLED_TEXT

    async def test_start_denied_without_roles_configured(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """An empty role list grants nobody, even members with roles."""
        await set_config(test_database)

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )

        assert sent_text(mock_interaction) == "You don't have permission to perform this action."
        assert await fetch_wars(test_database) == []

    async def test_end_denied_for_member_without_role(
        self,
        wars_cog: WarsCog,
        mock_interaction: MagicMock,
        mock_member: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """A member lacking the configured role sees the configured denial text."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID], no_permission_text="Nope.")
        mock_member.roles = []

        await wars_cog._handle_end(interaction=mock_interaction, winner_faction=WARDEN, date=None)

        assert sent_text(mock_interaction) == "Nope."

    async def test_status_needs_no_role(
        self,
        wars_cog: WarsCog,
        mock_interaction: MagicMock,
        mock_member: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Anyone can check the status."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        mock_member.roles = []

        await wars_cog._handle_status(interaction=mock_interaction)

        assert sent_text(mock_interaction) == "There is no active war."


# ===== START =====


class TestStart:
    """Starting a war stores it, answers, announces and emits an event."""

    async def test_start_creates_war_and_emits_event(
        self,
        wars_cog: WarsCog,
        mock_interaction: MagicMock,
        mock_channel: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """The war is persisted with a derived name and WAR_STARTED carries plain data."""
        await set_config(
            test_database, manage_roles=[MANAGER_ROLE_ID], notification_channel=CHANNEL_ID
        )

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )

        wars = await fetch_wars(test_database)
        assert len(wars) == 1
        war = wars[0]
        assert (war.name, war.number, war.faction, war.started_by) == (
            "War 120",
            120,
            WARDEN,
            MEMBER_ID,
        )
        assert war.ended_at is None
        assert sent_text(mock_interaction) == "War **War 120** started."
        mock_channel.send.assert_awaited_once()
        assert mock_channel.send.call_args.kwargs["embed"].title == "⚔️ War 120 has started"
        wars_cog.bot.event_bus.emit.assert_called_once()
        event_type, payload = wars_cog.bot.event_bus.emit.call_args[0]
        assert event_type == EventType.WAR_STARTED
        assert payload["war_id"] == war.id
        assert payload["guild_id"] == GUILD_ID
        assert payload["name"] == "War 120"
        assert payload["faction"] == WARDEN

    async def test_start_with_date(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """The optional date sets the start instant (UTC)."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date="2026-10-01 18:30"
        )

        (war,) = await fetch_wars(test_database)
        assert ensure_utc(war.started_at) == datetime(2026, 10, 1, 18, 30, tzinfo=UTC)

    async def test_start_without_channel_sends_no_notification(
        self,
        wars_cog: WarsCog,
        mock_interaction: MagicMock,
        mock_channel: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Without a notification channel only the ephemeral answer is sent."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )

        mock_channel.send.assert_not_called()
        assert len(await fetch_wars(test_database)) == 1

    async def test_start_while_active_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """A second start names the active war and stores nothing."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )
        mock_interaction.response.send_message.reset_mock()
        wars_cog.bot.event_bus.emit.reset_mock()

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=121, date=None
        )

        assert sent_text(mock_interaction) == (
            "**War 120** is still active. End it before starting a new war."
        )
        assert len(await fetch_wars(test_database)) == 1
        wars_cog.bot.event_bus.emit.assert_not_called()

    async def test_start_active_number_with_date_corrects_start(
        self,
        wars_cog: WarsCog,
        mock_interaction: MagicMock,
        mock_channel: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Repeating the active number with a date moves the start quietly."""
        await set_config(
            test_database, manage_roles=[MANAGER_ROLE_ID], notification_channel=CHANNEL_ID
        )
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )
        mock_interaction.response.send_message.reset_mock()
        mock_channel.send.reset_mock()
        wars_cog.bot.event_bus.emit.reset_mock()

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date="2026-10-01"
        )

        (war,) = await fetch_wars(test_database)
        assert ensure_utc(war.started_at) == datetime(2026, 10, 1, tzinfo=UTC)
        assert sent_text(mock_interaction) == "War **War 120** now starts at 2026-10-01 00:00."
        mock_channel.send.assert_not_called()
        wars_cog.bot.event_bus.emit.assert_not_called()

    async def test_start_number_not_above_last_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """Once war 60 ended, 59 is refused with both numbers in the message."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=60, date="2026-10-01"
        )
        await wars_cog._handle_end(interaction=mock_interaction, winner_faction=WARDEN, date=None)
        mock_interaction.response.send_message.reset_mock()
        wars_cog.bot.event_bus.emit.reset_mock()

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=59, date=None
        )

        assert sent_text(mock_interaction) == (
            "War number 59 must be higher than the last recorded war (60)."
        )
        assert len(await fetch_wars(test_database)) == 1
        wars_cog.bot.event_bus.emit.assert_not_called()

    async def test_start_invalid_date_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """A date the parser does not understand is answered before touching the database."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date="yesterday"
        )

        assert sent_text(mock_interaction) == (
            "Invalid date **yesterday**. Use YYYY-MM-DD or YYYY-MM-DD HH:MM (UTC)."
        )
        assert await fetch_wars(test_database) == []

    async def test_start_future_date_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """A start in the future is refused with the date echoed back."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        future = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%d")

        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=future
        )

        assert sent_text(mock_interaction) == f"The date **{future} 00:00** is in the future."
        assert await fetch_wars(test_database) == []


# ===== END =====


class TestEnd:
    """Ending a war closes it, answers, announces and emits an event."""

    async def test_end_closes_active_war(
        self,
        wars_cog: WarsCog,
        mock_interaction: MagicMock,
        mock_channel: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """The active war gets its end data and WAR_ENDED is emitted."""
        await set_config(
            test_database, manage_roles=[MANAGER_ROLE_ID], notification_channel=CHANNEL_ID
        )
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date="2026-10-01"
        )
        mock_interaction.response.send_message.reset_mock()
        mock_channel.send.reset_mock()
        wars_cog.bot.event_bus.emit.reset_mock()

        await wars_cog._handle_end(
            interaction=mock_interaction, winner_faction=COLONIAL, date="2026-10-04 12:00"
        )

        (war,) = await fetch_wars(test_database)
        assert ensure_utc(war.ended_at) == datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
        assert war.ended_by == MEMBER_ID
        assert war.winner_faction == COLONIAL
        assert sent_text(mock_interaction) == "War **War 120** ended after 3d 12h."
        embed = mock_channel.send.call_args.kwargs["embed"]
        assert embed.title == "🏁 War 120 has ended"
        assert embed.description == "Result: Defeat. Duration: 3d 12h"
        event_type, payload = wars_cog.bot.event_bus.emit.call_args[0]
        assert event_type == EventType.WAR_ENDED
        assert payload["war_id"] == war.id
        assert payload["winner_faction"] == COLONIAL
        assert payload["ended_at"] is not None

    async def test_end_without_active_war(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """Ending with nothing active answers the configured text and emits nothing."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])

        await wars_cog._handle_end(interaction=mock_interaction, winner_faction=WARDEN, date=None)

        assert sent_text(mock_interaction) == "There is no active war to end."
        wars_cog.bot.event_bus.emit.assert_not_called()

    async def test_end_before_start_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """An end date at or before the start keeps the war open."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date="2026-10-05 10:00"
        )
        mock_interaction.response.send_message.reset_mock()
        wars_cog.bot.event_bus.emit.reset_mock()

        await wars_cog._handle_end(
            interaction=mock_interaction, winner_faction=WARDEN, date="2026-10-01"
        )

        assert sent_text(mock_interaction) == (
            "The end date must be after the start of **War 120** (2026-10-05 10:00)."
        )
        (war,) = await fetch_wars(test_database)
        assert war.ended_at is None
        wars_cog.bot.event_bus.emit.assert_not_called()

    async def test_end_invalid_date_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """A malformed date is answered and the war stays open."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )
        mock_interaction.response.send_message.reset_mock()

        await wars_cog._handle_end(
            interaction=mock_interaction, winner_faction=WARDEN, date="01/10/2026"
        )

        assert "Invalid date **01/10/2026**" in sent_text(mock_interaction)
        (war,) = await fetch_wars(test_database)
        assert war.ended_at is None

    async def test_end_future_date_is_rejected(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """An end in the future is refused."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID])
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )
        mock_interaction.response.send_message.reset_mock()
        future = (datetime.now(UTC) + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")

        await wars_cog._handle_end(interaction=mock_interaction, winner_faction=WARDEN, date=future)

        assert sent_text(mock_interaction) == f"The date **{future}** is in the future."
        (war,) = await fetch_wars(test_database)
        assert war.ended_at is None


# ===== STATUS =====


class TestStatus:
    """Status reports the active war through the configured template."""

    async def test_status_with_active_war(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """The active template is filled with the war placeholders."""
        await set_config(
            test_database,
            manage_roles=[MANAGER_ROLE_ID],
            status_active_text="{name} / {status} / {number}",
        )
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date=None
        )
        mock_interaction.response.send_message.reset_mock()

        await wars_cog._handle_status(interaction=mock_interaction)

        assert sent_text(mock_interaction) == "War 120 / Active / 120"

    async def test_status_after_end_reports_none(
        self, wars_cog: WarsCog, mock_interaction: MagicMock, test_database: DatabaseService
    ) -> None:
        """Once ended, the war no longer shows as active."""
        await set_config(test_database, manage_roles=[MANAGER_ROLE_ID], status_none_text="Peace.")
        await wars_cog._handle_start(
            interaction=mock_interaction, faction=WARDEN, number=120, date="2026-10-01"
        )
        await wars_cog._handle_end(interaction=mock_interaction, winner_faction=WARDEN, date=None)
        mock_interaction.response.send_message.reset_mock()

        await wars_cog._handle_status(interaction=mock_interaction)

        assert sent_text(mock_interaction) == "Peace."


# ===== NOTIFICATIONS =====


class TestNotifications:
    """Announcement failures never break the command."""

    async def test_skips_non_text_channel(self, mock_guild: MagicMock) -> None:
        """A channel that is not a text channel is skipped."""
        mock_guild.get_channel.return_value = MagicMock(spec=discord.VoiceChannel)
        config = {
            ConfigKey.NOTIFICATION_CHANNEL: CHANNEL_ID,
            ConfigKey.STARTED_NOTIFICATION: {"title": "x"},
        }

        await notifications.send_war_notification(
            guild=mock_guild,
            config=config,
            template_key=ConfigKey.STARTED_NOTIFICATION,
            member=MagicMock(spec=discord.Member),
            extra_data={},
            label="started",
        )

    @pytest.mark.parametrize(
        "error",
        [discord.Forbidden(MagicMock(status=403), "forbidden"), RuntimeError("boom")],
    )
    async def test_send_errors_are_logged(
        self, mock_guild: MagicMock, mock_channel: MagicMock, error: Exception
    ) -> None:
        """Forbidden and unexpected errors are swallowed after logging."""
        mock_channel.send.side_effect = error
        config = {
            ConfigKey.NOTIFICATION_CHANNEL: CHANNEL_ID,
            ConfigKey.ENDED_NOTIFICATION: {"title": "x"},
        }

        await notifications.send_war_notification(
            guild=mock_guild,
            config=config,
            template_key=ConfigKey.ENDED_NOTIFICATION,
            member=MagicMock(spec=discord.Member),
            extra_data={},
            label="ended",
        )

        mock_channel.send.assert_awaited_once()


# ===== SETUP / TEARDOWN =====


class TestSetupAndTeardown:
    """Extension entry points register the schema and clean up."""

    async def test_setup_registers_schema_and_adds_cog(self, mock_discord_bot: MagicMock) -> None:
        """Setup registers the schema and adds the cog."""
        mock_discord_bot.add_cog = AsyncMock()

        await setup(mock_discord_bot)

        mock_discord_bot.add_cog.assert_awaited_once()
        assert isinstance(mock_discord_bot.add_cog.call_args[0][0], WarsCog)
        assert get_config_schema_service().get_schema(COG_NAME) == WARS_CONFIG_SCHEMA

    async def test_teardown_unregisters_commands_and_schema(
        self, mock_discord_bot: MagicMock, mock_guild: MagicMock
    ) -> None:
        """Teardown removes tracked commands and the schema."""
        mock_discord_bot.add_cog = AsyncMock()
        mock_discord_bot.get_guild = MagicMock(return_value=mock_guild)
        await setup(mock_discord_bot)
        cog = mock_discord_bot.add_cog.call_args[0][0]
        cog._registered_commands[GUILD_ID] = {ConfigKey.COMMAND_NAME: "war"}
        mock_discord_bot.get_cog = MagicMock(return_value=cog)

        await teardown(mock_discord_bot)

        mock_discord_bot.tree.remove_command.assert_called_once_with("war", guild=mock_guild)
        assert get_config_schema_service().get_schema(COG_NAME) is None
        # Re-register for other tests in the session
        get_config_schema_service().register_schema(WARS_CONFIG_SCHEMA)

    async def test_teardown_without_cog_only_drops_schema(
        self, mock_discord_bot: MagicMock
    ) -> None:
        """Teardown tolerates the cog not being loaded."""
        get_config_schema_service().register_schema(WARS_CONFIG_SCHEMA)

        await teardown(mock_discord_bot)

        mock_discord_bot.tree.remove_command.assert_not_called()
        get_config_schema_service().register_schema(WARS_CONFIG_SCHEMA)
