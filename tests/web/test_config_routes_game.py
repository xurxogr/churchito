"""Config routes keep cogs off while the guild plays a game they don't support."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.bot import BOT_CONFIG_SCHEMA
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import BOT_COG_NAME, GAME_KEY, Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.common.services.config_schema_service import ConfigSchemaService
from discord_bot.web.game_cogs import GameChangeResult, game_block_message
from discord_bot.web.routers.config import (
    _render_cog_settings,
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


class TestToggleGameCog:
    """Turning a cog on needs a game it supports."""

    @pytest.mark.parametrize("game", [Game.NONE, Game.ANVIL])
    async def test_enabling_with_unsupported_game_is_refused(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
        game: Game,
    ) -> None:
        """The state is not flipped, the cog is not told and the user sees why."""
        service = _config_service(game=game, enabled=False)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_toggled", new_callable=AsyncMock) as notify,
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock) as render,
        ):
            await toggle_cog(request_mock, GUILD_ID, GAME_COG, test_user, test_session)

        service.set_cog_enabled.assert_not_called()
        notify.assert_not_called()
        assert render.call_args.kwargs["error"] == game_block_message(schema=GAME_SCHEMA, lang="en")

    async def test_disabling_without_game_is_allowed(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """A game cog left on can always be switched off."""
        service = _config_service(game=Game.NONE, enabled=True)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_toggled", new_callable=AsyncMock, return_value=None),
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock),
        ):
            await toggle_cog(request_mock, GUILD_ID, GAME_COG, test_user, test_session)

        service.set_cog_enabled.assert_awaited_once_with(GUILD_ID, GAME_COG, False)

    async def test_enabling_with_game_is_allowed(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """With a game set the toggle works as usual."""
        service = _config_service(game=Game.FOXHOLE, enabled=False)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
            patch(f"{ROUTER}.notify_cog_toggled", new_callable=AsyncMock, return_value=None),
            patch(f"{ROUTER}._render_cog_settings", new_callable=AsyncMock),
        ):
            await toggle_cog(request_mock, GUILD_ID, GAME_COG, test_user, test_session)

        service.set_cog_enabled.assert_awaited_once_with(GUILD_ID, GAME_COG, True)


class TestSaveGame:
    """Saving the game hands off to apply_game_change and shows its outcome."""

    RESULT = GameChangeResult(disabled_cogs=[GAME_COG], errors=["boom"])

    async def test_single_option_save(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_user: dict[str, Any],
        test_session: AsyncSession,
    ) -> None:
        """The disabled cogs reach the render so the sidebar can refresh."""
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
        assert render.call_args.kwargs["game_disabled_cogs"] == [GAME_COG]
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
        assert render.call_args.kwargs["game_disabled_cogs"] == [GAME_COG]
        assert render.call_args.kwargs["error"] == "boom"


class TestRenderGameContext:
    """The partial learns whether the cog is blocked and which tabs to refresh."""

    @pytest.mark.parametrize(
        ("game", "blocked"), [(Game.NONE, True), (Game.ANVIL, True), (Game.FOXHOLE, False)]
    )
    async def test_context_flags(
        self,
        request_mock: MagicMock,
        schema_service: ConfigSchemaService,
        test_session: AsyncSession,
        game: Game,
        blocked: bool,
    ) -> None:
        """The block message follows the game; game_disabled_cogs is passed through."""
        service = _config_service(game=game, enabled=False)

        with (
            patch(f"{ROUTER}.get_config_schema_service", return_value=schema_service),
            patch(f"{ROUTER}.ConfigService", return_value=service),
        ):
            await _render_cog_settings(
                request=request_mock,
                guild_id=GUILD_ID,
                cog_name=GAME_COG,
                session=test_session,
                game_disabled_cogs=[GAME_COG],
            )

        context = request_mock.app.state.templates.TemplateResponse.call_args.kwargs["context"]
        expected = game_block_message(schema=GAME_SCHEMA, lang="en") if blocked else None
        assert context["game_block_message"] == expected
        assert context["game_disabled_cogs"] == [GAME_COG]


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
