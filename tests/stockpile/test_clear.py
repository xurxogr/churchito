"""Tests for the stockpile clear command (delete every stockpile of a guild)."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.database import DatabaseService
from discord_bot.stockpile.clear_view import ClearConfirmView
from discord_bot.stockpile.cog import STOCKPILE_COMMANDS, StockpileCog
from discord_bot.stockpile.config import COG_NAME, STOCKPILE_CONFIG_SCHEMA
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.service import StockpileService

GUILD_ID = 123456789
OTHER_GUILD_ID = 987654321
CLEAR_ROLE_ID = 100


@pytest.fixture
def stockpile_cog(test_database: DatabaseService) -> StockpileCog:
    """Cog bound to the test database, with the pinned board stubbed out."""
    schema_service = get_config_schema_service()
    if not schema_service.get_schema(COG_NAME):
        schema_service.register_schema(STOCKPILE_CONFIG_SCHEMA)
    bot: Any = MagicMock()
    bot.database = test_database
    cog = StockpileCog(bot)
    cog._update_pinned_message = AsyncMock()
    return cog


@pytest.fixture
def mock_guild() -> MagicMock:
    """Guild without channels, roles or members."""
    guild = MagicMock(spec=discord.Guild)
    guild.id = GUILD_ID
    guild.name = "Test Guild"
    guild.get_channel = MagicMock(return_value=None)
    return guild


@pytest.fixture
def mock_member(mock_guild: MagicMock) -> MagicMock:
    """Member holding the clear role."""
    role = MagicMock(spec=discord.Role)
    role.id = CLEAR_ROLE_ID
    member = MagicMock(spec=discord.Member)
    member.id = 111222333
    member.display_name = "TestUser"
    member.mention = "<@111222333>"
    member.guild = mock_guild
    member.roles = [role]
    return member


def _interaction(*, guild: MagicMock, member: MagicMock) -> MagicMock:
    """Build an interaction whose responses are recorded.

    Args:
        guild (MagicMock): Guild of the interaction
        member (MagicMock): Member who interacts

    Returns:
        MagicMock: Interaction mock
    """
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild = guild
    interaction.user = member
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


@pytest.fixture
def mock_interaction(mock_guild: MagicMock, mock_member: MagicMock) -> MagicMock:
    """Interaction of the slash command."""
    return _interaction(guild=mock_guild, member=mock_member)


@pytest.fixture
def button_interaction(mock_guild: MagicMock, mock_member: MagicMock) -> MagicMock:
    """Interaction of a button click."""
    return _interaction(guild=mock_guild, member=mock_member)


async def _setup_guild(
    *, database: DatabaseService, clear_roles: list[int], stockpiles: dict[int, int]
) -> None:
    """Enable the cog, set the clear roles and create stockpiles.

    Args:
        database (DatabaseService): Test database
        clear_roles (list[int]): Roles allowed to clear
        stockpiles (dict[int, int]): Guild ID -> number of stockpiles to create
    """
    async with database.session() as session:
        config_service = ConfigService(session)
        await config_service.set_cog_enabled(guild_id=GUILD_ID, cog_name=COG_NAME, enabled=True)
        await config_service.set_value(
            guild_id=GUILD_ID, cog_name=COG_NAME, key=ConfigKey.CLEAR_ROLES, value=clear_roles
        )
        service = StockpileService(session)
        for guild_id, amount in stockpiles.items():
            for index in range(amount):
                await service.create(
                    guild_id=guild_id,
                    hex_key="AcrithiaHex",
                    city="Patridia",
                    name=f"S{index}",
                    code="123456",
                    view_roles=[],
                    created_by=1,
                    guild_name="Test Guild",
                )
        await session.commit()


async def _count(database: DatabaseService, guild_id: int) -> int:
    """Count the stockpiles of a guild.

    Args:
        database (DatabaseService): Test database
        guild_id (int): Guild ID

    Returns:
        int: Number of stockpiles
    """
    async with database.session() as session:
        return await StockpileService(session).count_for_guild(guild_id)


async def _ask(cog: StockpileCog, interaction: MagicMock) -> ClearConfirmView:
    """Run the command and return the confirmation view it posted.

    Args:
        cog (StockpileCog): Stockpile cog
        interaction (MagicMock): Command interaction

    Returns:
        ClearConfirmView: View attached to the question
    """
    await cog._handle_stockpile_clear(interaction)
    view = interaction.response.send_message.call_args.kwargs["view"]
    assert isinstance(view, ClearConfirmView)
    return view


class TestClearCommandRegistration:
    """The clear command is registered like the other stockpile commands."""

    def test_clear_command_is_registered(self) -> None:
        """Test the clear command has a configurable name and default."""
        assert STOCKPILE_COMMANDS["clear"][:2] == (ConfigKey.CLEAR_COMMAND_NAME, "stockpile_clear")
        assert ConfigKey.CLEAR_COMMAND_NAME in StockpileCog.command_registration_keys


class TestStockpileClearCommand:
    """Tests for the stockpile clear command handler."""

    async def test_nobody_may_clear_by_default(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that without clear roles configured the command is refused."""
        await _setup_guild(database=test_database, clear_roles=[], stockpiles={GUILD_ID: 2})

        await stockpile_cog._handle_stockpile_clear(mock_interaction)

        call = mock_interaction.response.send_message.call_args
        assert "permission" in call.args[0].lower()
        assert "view" not in call.kwargs
        assert await _count(test_database, GUILD_ID) == 2

    async def test_member_without_clear_role_is_refused(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that a member without any clear role cannot clear."""
        await _setup_guild(database=test_database, clear_roles=[999], stockpiles={GUILD_ID: 1})

        await stockpile_cog._handle_stockpile_clear(mock_interaction)

        assert "view" not in mock_interaction.response.send_message.call_args.kwargs
        assert await _count(test_database, GUILD_ID) == 1

    async def test_empty_guild_answers_nothing_to_delete(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that a guild without stockpiles gets the empty text and no buttons."""
        await _setup_guild(
            database=test_database, clear_roles=[CLEAR_ROLE_ID], stockpiles={OTHER_GUILD_ID: 1}
        )

        await stockpile_cog._handle_stockpile_clear(mock_interaction)

        call = mock_interaction.response.send_message.call_args
        assert call.args[0] == "There are no stockpiles to delete."
        assert call.kwargs["ephemeral"] is True
        assert "view" not in call.kwargs

    async def test_asks_for_confirmation_before_deleting(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that the command only asks: nothing is deleted until confirmed."""
        await _setup_guild(
            database=test_database, clear_roles=[CLEAR_ROLE_ID], stockpiles={GUILD_ID: 3}
        )

        view = await _ask(stockpile_cog, mock_interaction)

        call = mock_interaction.response.send_message.call_args
        assert "3" in call.args[0]
        assert call.kwargs["ephemeral"] is True
        assert view.origin is mock_interaction
        assert await _count(test_database, GUILD_ID) == 3

    async def test_confirm_deletes_only_this_guild(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        button_interaction: MagicMock,
        mock_member: MagicMock,
        mock_guild: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that confirming deletes the guild's stockpiles, notifies and refreshes the board."""
        await _setup_guild(
            database=test_database,
            clear_roles=[CLEAR_ROLE_ID],
            stockpiles={GUILD_ID: 3, OTHER_GUILD_ID: 2},
        )
        view = await _ask(stockpile_cog, mock_interaction)

        with patch(
            "discord_bot.stockpile.handlers.clear.send_clear_notification", new=AsyncMock()
        ) as notify:
            await view._confirm(button_interaction)

        assert await _count(test_database, GUILD_ID) == 0
        assert await _count(test_database, OTHER_GUILD_ID) == 2
        button_interaction.response.edit_message.assert_awaited_once_with(
            content="Deleted **3** stockpiles.", view=None
        )
        assert notify.await_args is not None
        assert notify.await_args.kwargs["count"] == 3
        assert notify.await_args.kwargs["cleared_by"] is mock_member
        stockpile_cog._update_pinned_message.assert_awaited_once_with(mock_guild)

    async def test_second_click_does_nothing(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        button_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that only the first button press is acted on."""
        await _setup_guild(
            database=test_database, clear_roles=[CLEAR_ROLE_ID], stockpiles={GUILD_ID: 1}
        )
        view = await _ask(stockpile_cog, mock_interaction)

        await view._confirm(button_interaction)
        await view._confirm(button_interaction)
        await view._cancel(button_interaction)

        button_interaction.response.edit_message.assert_awaited_once()

    async def test_cancel_keeps_stockpiles(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        button_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that cancelling deletes nothing and shows the cancelled text."""
        await _setup_guild(
            database=test_database, clear_roles=[CLEAR_ROLE_ID], stockpiles={GUILD_ID: 2}
        )
        view = await _ask(stockpile_cog, mock_interaction)

        await view._cancel(button_interaction)

        assert await _count(test_database, GUILD_ID) == 2
        button_interaction.response.edit_message.assert_awaited_once_with(
            content="Cancelled. No stockpile was deleted.", view=None
        )
        stockpile_cog._update_pinned_message.assert_not_awaited()

    async def test_timeout_replaces_question(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that an unanswered question turns into the cancelled text."""
        await _setup_guild(
            database=test_database, clear_roles=[CLEAR_ROLE_ID], stockpiles={GUILD_ID: 2}
        )
        view = await _ask(stockpile_cog, mock_interaction)

        await view.on_timeout()

        mock_interaction.edit_original_response.assert_awaited_once_with(
            content="Cancelled. No stockpile was deleted.", view=None
        )
        assert await _count(test_database, GUILD_ID) == 2

    async def test_timeout_after_answer_does_nothing(
        self,
        stockpile_cog: StockpileCog,
        mock_interaction: MagicMock,
        button_interaction: MagicMock,
        test_database: DatabaseService,
    ) -> None:
        """Test that the timeout leaves an answered question alone."""
        await _setup_guild(
            database=test_database, clear_roles=[CLEAR_ROLE_ID], stockpiles={GUILD_ID: 1}
        )
        view = await _ask(stockpile_cog, mock_interaction)
        await view._cancel(button_interaction)

        await view.on_timeout()

        mock_interaction.edit_original_response.assert_not_awaited()

    async def test_timeout_survives_expired_interaction(self) -> None:
        """Test that a failed edit on timeout is swallowed (the token may have expired)."""
        view = ClearConfirmView(
            confirm_label="Yes",
            cancel_label="No",
            cancelled_text="Cancelled",
            on_confirm=AsyncMock(),
            timeout=1,
        )
        origin = MagicMock()
        origin.edit_original_response = AsyncMock(
            side_effect=discord.HTTPException(MagicMock(status=404), "Unknown")
        )
        view.origin = origin

        await view.on_timeout()

        origin.edit_original_response.assert_awaited_once()
