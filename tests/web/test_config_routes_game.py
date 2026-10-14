"""Config routes hide the cogs the guild's game doesn't support."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.bot import BOT_CONFIG_SCHEMA
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import BOT_COG_NAME, GAME_KEY, Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.common.services.config_schema_service import ConfigSchemaService
from discord_bot.web.game_cogs import GameChangeResult
from discord_bot.web.routers.config import (
    _render_cog_settings,
    cog_settings,
    guild_config,
    toggle_cog,
    update_option,
    update_options_batch,
)

GUILD_ID = 111222333
GAME_COG = "game_cog"
ROUTER = "discord_bot.web.routers.config"
GAME_SCHEMA = CogConfigSchema(
    cog_name=GAME_COG, display_name="Game cog", games=frozenset({Game.FOXHOLE})
)
OPTIONS_COG = "options_cog"
OPTIONS_SCHEMA = CogConfigSchema(
    cog_name=OPTIONS_COG,
    display_name="Options cog",
    options=[
        ConfigOption(
            key="shard",
            name="Shard",
            option_type=ConfigOptionType.TEXT_CHOICE,
            choices=[("LIVE", "LIVE")],
            default="",
            games=frozenset({Game.FOXHOLE}),
        ),
        ConfigOption(
            key="faction",
            name="Faction",
            option_type=ConfigOptionType.TEXT_CHOICE,
            choices=[("Warden", "warden"), ("Pagans", "pagans")],
            choices_by_game={
                Game.FOXHOLE: [("Warden", "warden")],
                Game.ANVIL: [("Pagans", "pagans")],
            },
            default="",
        ),
    ],
)


@pytest.fixture
def schema_service() -> ConfigSchemaService:
    """Schema service with the bot schema and one game cog.

    Returns:
        ConfigSchemaService: Schema service
    """
    service = ConfigSchemaService()
    service.register_schema(BOT_CONFIG_SCHEMA)
    service.register_schema(GAME_SCHEMA)
    service.register_schema(OPTIONS_SCHEMA)
    return service


@pytest.fixture
def request_mock(simple_app: FastAPI) -> MagicMock:
    """Request with mocked templates and a bot that sees the guild.

    Args:
        simple_app (FastAPI): Application

    Returns:
        MagicMock: Mock request
    """
    request = MagicMock(spec=Request)
    request.app = simple_app
    request.scope = {"root_path": ""}
    request.headers = {"content-type": "application/json"}
    request.app.state.templates = MagicMock(spec=Jinja2Templates)
    guild = MagicMock()
    guild.id = GUILD_ID
    request.app.state.bot = MagicMock()
    request.app.state.bot.get_guild.return_value = guild
    return request


def _config_service(*, game: Game, enabled: bool) -> MagicMock:
    """Config service mock with a stored game and one enabled state.

    Args:
        game (Game): Game stored in the bot settings
        enabled (bool): Current enabled state of the cog

    Returns:
        MagicMock: Config service mock
    """
    service = MagicMock()
    service.get_game = AsyncMock(return_value=game)
    service.is_cog_enabled = AsyncMock(return_value=enabled)
    service.set_cog_enabled = AsyncMock()
    service.set_value = AsyncMock(return_value=(True, None))
    service.set_values = AsyncMock(return_value=([GAME_KEY], {}))
    service.get_all_config = AsyncMock(return_value={})
    return service


class TestHiddenGameCog:
    """A cog the guild's game doesn't support is hidden: every route answers 404."""

    @pytest.mark.parametrize(("game", "enabled"), [(Game.NONE, False), (Game.ANVIL, True)])
    async def test_toggle_is_not_found(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
        game: Game,
        enabled: bool,
    ) -> None:
        """The state is not flipped and the cog is not told."""
        service = _config_service(game=game, enabled=enabled)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_toggled", new_callable=AsyncMock) as notify,
            pytest.raises(HTTPException) as exc_info,
        ):
            await toggle_cog(request_mock, GUILD_ID, GAME_COG, test_user, test_session)

        assert exc_info.value.status_code == 404
        service.set_cog_enabled.assert_not_called()
        notify.assert_not_called()

    async def test_settings_are_not_found(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """The settings partial is not rendered."""
        service = _config_service(game=Game.ANVIL, enabled=False)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            pytest.raises(HTTPException) as exc_info,
        ):
            await cog_settings(request_mock, GUILD_ID, GAME_COG, test_user, test_session)

        assert exc_info.value.status_code == 404
        request_mock.app.state.templates.TemplateResponse.assert_not_called()

    async def test_saves_are_not_found(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """Neither the single nor the batch save stores anything."""
        service = _config_service(game=Game.ANVIL, enabled=False)
        request_mock.json = AsyncMock(return_value={"options": {"anything": "x"}})

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
        ):
            with pytest.raises(HTTPException) as single:
                await update_option(
                    request_mock, GUILD_ID, GAME_COG, "anything", test_user, test_session, "x"
                )
            with pytest.raises(HTTPException) as batch:
                await update_options_batch(
                    request_mock, GUILD_ID, GAME_COG, test_user, test_session
                )

        assert single.value.status_code == batch.value.status_code == 404
        service.set_value.assert_not_called()
        service.set_values.assert_not_called()

    async def test_enabling_with_game_is_allowed(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """With a supported game the toggle works as usual."""
        service = _config_service(game=Game.FOXHOLE, enabled=False)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_toggled", new_callable=AsyncMock, return_value=None),
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock),
        ):
            await toggle_cog(request_mock, GUILD_ID, GAME_COG, test_user, test_session)

        service.set_cog_enabled.assert_awaited_once_with(GUILD_ID, GAME_COG, True)


class TestGuildConfigTabs:
    """The sidebar lists only the cogs the guild's game supports."""

    @pytest.mark.parametrize(
        ("game", "visible"),
        [
            (Game.NONE, [BOT_COG_NAME, OPTIONS_COG]),
            (Game.FOXHOLE, [BOT_COG_NAME, GAME_COG, OPTIONS_COG]),
        ],
    )
    async def test_unsupported_cogs_are_left_out(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
        game: Game,
        visible: list[str],
    ) -> None:
        """The bot comes first; cogs restricted to other games don't appear."""
        service = _config_service(game=game, enabled=False)
        service.get_enabled_cogs = AsyncMock(return_value={GAME_COG: True})

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}._get_guild_info", return_value={"id": GUILD_ID}),
        ):
            await guild_config(request_mock, GUILD_ID, test_user, test_session)

        context = request_mock.app.state.templates.TemplateResponse.call_args.kwargs["context"]
        assert [cog["name"] for cog in context["cogs"]] == visible


class TestSaveGame:
    """Saving the game hands off to apply_game_change and refreshes the sidebar."""

    RESULT = GameChangeResult(game_changed=True, disabled_cogs=[GAME_COG], errors=["boom"])

    async def test_single_option_save(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """A game change asks the render to refresh the tabs."""
        service = _config_service(game=Game.NONE, enabled=True)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_config_changed", new_callable=AsyncMock, return_value=None),
            patch(
                f"{ROUTER}.apply_game_change", new_callable=AsyncMock, return_value=self.RESULT
            ) as apply,
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock) as render,
        ):
            await update_option(
                request_mock,
                GUILD_ID,
                BOT_COG_NAME,
                GAME_KEY,
                test_user,
                test_session,
                value=Game.NONE.value,
            )

        assert apply.call_args.kwargs["cog_name"] == BOT_COG_NAME
        assert apply.call_args.kwargs["keys"] == [GAME_KEY]
        assert render.call_args.kwargs["refresh_tabs"] is True
        assert render.call_args.kwargs["error"] == "boom"

    async def test_batch_save(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """The batch endpoint does the same with the keys it saved."""
        service = _config_service(game=Game.NONE, enabled=True)
        request_mock.json = AsyncMock(return_value={"options": {GAME_KEY: Game.NONE.value}})

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_config_changed", new_callable=AsyncMock, return_value=None),
            patch(
                f"{ROUTER}.apply_game_change", new_callable=AsyncMock, return_value=self.RESULT
            ) as apply,
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock) as render,
        ):
            await update_options_batch(
                request_mock, GUILD_ID, BOT_COG_NAME, test_user, test_session
            )

        assert apply.call_args.kwargs["keys"] == [GAME_KEY]
        assert render.call_args.kwargs["refresh_tabs"] is True
        assert render.call_args.kwargs["error"] == "boom"


class TestRenderTabs:
    """The partial carries the sidebar tabs only when asked to refresh them."""

    @pytest.mark.parametrize(
        ("refresh", "game", "expected"),
        [
            (False, Game.NONE, None),
            (True, Game.NONE, [BOT_COG_NAME, OPTIONS_COG]),
            (True, Game.FOXHOLE, [BOT_COG_NAME, GAME_COG, OPTIONS_COG]),
        ],
    )
    async def test_cog_tabs(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_session: AsyncSession,
        refresh: bool,
        game: Game,
        expected: list[str] | None,
    ) -> None:
        """The refreshed tabs follow the game just saved."""
        service = _config_service(game=game, enabled=False)
        service.get_enabled_cogs = AsyncMock(return_value={})

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
        ):
            await _render_cog_settings(
                request=request_mock,
                guild_id=GUILD_ID,
                cog_name=BOT_COG_NAME,
                session=test_session,
                refresh_tabs=refresh,
            )

        context = request_mock.app.state.templates.TemplateResponse.call_args.kwargs["context"]
        tabs = context["cog_tabs"]
        assert (None if tabs is None else [tab["name"] for tab in tabs]) == expected


class TestGameDependentOptions:
    """The dashboard shows and accepts only what the guild's game offers."""

    @pytest.mark.parametrize(
        ("game", "keys", "faction_values"),
        [
            (Game.FOXHOLE, ["shard", "faction"], ["warden"]),
            (Game.ANVIL, ["faction"], ["pagans"]),
        ],
    )
    async def test_render_follows_the_game(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_session: AsyncSession,
        game: Game,
        keys: list[str],
        faction_values: list[str],
    ) -> None:
        """Anvil hides the shard; each game lists its own factions."""
        service = _config_service(game=game, enabled=True)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.get_locked_options", return_value={}),
        ):
            await _render_cog_settings(
                request=request_mock,
                guild_id=GUILD_ID,
                cog_name=OPTIONS_COG,
                session=test_session,
            )

        context = request_mock.app.state.templates.TemplateResponse.call_args.kwargs["context"]
        options = {option["key"]: option for option in context["options"]}
        assert list(options) == keys
        assert [value for _, value in options["faction"]["choices"]] == faction_values

    @pytest.mark.parametrize(("key", "value"), [("shard", "LIVE"), ("faction", "warden")])
    async def test_single_save_rejects_what_the_game_does_not_offer(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
        key: str,
        value: str,
    ) -> None:
        """On Anvil the shard does not exist and Foxhole factions are not valid."""
        service = _config_service(game=Game.ANVIL, enabled=True)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.get_locked_options", return_value={}),
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock) as render,
        ):
            await update_option(
                request_mock, GUILD_ID, OPTIONS_COG, key, test_user, test_session, value=value
            )

        service.set_value.assert_not_called()
        assert render.call_args.kwargs["error"].startswith(f"{key}: ")

    async def test_single_save_accepts_the_games_choice(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """An Anvil faction is saved on Anvil."""
        service = _config_service(game=Game.ANVIL, enabled=True)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.get_locked_options", return_value={}),
            patch(f"{ROUTER}.notify_cog_config_changed", new_callable=AsyncMock, return_value=None),
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock),
        ):
            await update_option(
                request_mock,
                GUILD_ID,
                OPTIONS_COG,
                "faction",
                test_user,
                test_session,
                value="pagans",
            )

        service.set_value.assert_awaited_once_with(
            guild_id=GUILD_ID, cog_name=OPTIONS_COG, key="faction", value="pagans"
        )

    async def test_batch_save_skips_what_the_game_does_not_offer(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """The hidden shard and the foreign faction are reported, nothing is saved."""
        service = _config_service(game=Game.ANVIL, enabled=True)
        request_mock.json = AsyncMock(
            return_value={"options": {"shard": "LIVE", "faction": "warden"}}
        )

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.get_locked_options", return_value={}),
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock) as render,
        ):
            await update_options_batch(request_mock, GUILD_ID, OPTIONS_COG, test_user, test_session)

        service.set_values.assert_not_called()
        error = render.call_args.kwargs["error"]
        assert "shard: " in error
        assert "faction: " in error
