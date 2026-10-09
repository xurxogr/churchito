"""Tests for keeping cogs off while the guild plays a game they don't support."""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.services.config_schema_service import ConfigSchemaService
from discord_bot.common.services.guild_game import BOT_COG_NAME, GAME_KEY
from discord_bot.web.game_cogs import apply_game_change, game_block_message, is_blocked_by_game

GUILD_ID = 111222333

GAME_SCHEMA = CogConfigSchema(
    cog_name="game_cog", display_name="Game cog", games=frozenset({Game.FOXHOLE, Game.ANVIL})
)
FOXHOLE_SCHEMA = CogConfigSchema(
    cog_name="foxhole_cog", display_name="Foxhole cog", games=frozenset({Game.FOXHOLE})
)
FREE_SCHEMA = CogConfigSchema(cog_name="free_cog", display_name="Free cog")


def _config_service(*, game: Game, enabled: dict[str, bool] | None = None) -> MagicMock:
    """Config service mock with a stored game and per-cog enabled state.

    Args:
        game (Game): Game stored in the bot settings
        enabled (dict[str, bool] | None): Enabled state per cog name

    Returns:
        MagicMock: Config service mock
    """
    state = dict(enabled or {})

    async def is_cog_enabled(guild_id: int, cog_name: str, default: bool = True) -> bool:
        return state.get(cog_name, default)

    async def set_cog_enabled(guild_id: int, cog_name: str, enabled: bool) -> None:
        state[cog_name] = enabled

    service = MagicMock()
    service.get_value = AsyncMock(return_value=game.value)
    service.is_cog_enabled = AsyncMock(side_effect=is_cog_enabled)
    service.set_cog_enabled = AsyncMock(side_effect=set_cog_enabled)
    return service


@pytest.fixture
def schema_service() -> ConfigSchemaService:
    """Schema service with a game cog, a Foxhole-only cog and a free cog.

    Returns:
        ConfigSchemaService: Schema service
    """
    service = ConfigSchemaService()
    for schema in (GAME_SCHEMA, FREE_SCHEMA, FOXHOLE_SCHEMA):
        service.register_schema(schema)
    return service


@pytest.fixture
def session() -> MagicMock:
    """Database session mock.

    Returns:
        MagicMock: Session with an async commit
    """
    mock = MagicMock()
    mock.commit = AsyncMock()
    return mock


async def _apply(
    *,
    schema_service: ConfigSchemaService,
    session: MagicMock,
    service: MagicMock,
    cog_name: str = BOT_COG_NAME,
    keys: list[str] | None = None,
    notify: Any = None,
) -> Any:
    """Run apply_game_change with the schema service and notifier patched.

    Args:
        schema_service (ConfigSchemaService): Schema service to use
        session (MagicMock): Session mock
        service (MagicMock): Config service mock
        cog_name (str): Cog whose settings were saved
        keys (list[str] | None): Saved keys, the game by default
        notify (Any): Replacement for notify_cog_toggled

    Returns:
        Any: The GameChangeResult
    """
    with (
        patch("discord_bot.web.game_cogs.get_config_schema_service", return_value=schema_service),
        patch(
            "discord_bot.web.game_cogs.notify_cog_toggled",
            notify or AsyncMock(return_value=None),
        ),
    ):
        return await apply_game_change(
            request=MagicMock(),
            session=session,
            config_service=service,
            guild_id=GUILD_ID,
            cog_name=cog_name,
            keys=keys if keys is not None else [GAME_KEY],
        )


class TestIsBlockedByGame:
    """A cog cannot run while the guild plays a game it doesn't support."""

    async def test_unrestricted_cog_is_never_blocked(self) -> None:
        """Cogs without games skip the lookup entirely."""
        service = _config_service(game=Game.NONE)

        blocked = await is_blocked_by_game(
            config_service=service, guild_id=GUILD_ID, schema=FREE_SCHEMA
        )

        assert blocked is False
        service.get_value.assert_not_called()

    @pytest.mark.parametrize(
        ("schema", "game", "expected"),
        [
            (GAME_SCHEMA, Game.NONE, True),
            (GAME_SCHEMA, Game.FOXHOLE, False),
            (GAME_SCHEMA, Game.ANVIL, False),
            (FOXHOLE_SCHEMA, Game.NONE, True),
            (FOXHOLE_SCHEMA, Game.FOXHOLE, False),
            (FOXHOLE_SCHEMA, Game.ANVIL, True),
        ],
    )
    async def test_blocked_unless_game_supported(
        self, schema: CogConfigSchema, game: Game, expected: bool
    ) -> None:
        """Only the cog's own games unblock it."""
        service = _config_service(game=game)

        blocked = await is_blocked_by_game(config_service=service, guild_id=GUILD_ID, schema=schema)

        assert blocked is expected


class TestGameBlockMessage:
    """The message names the games the cog works with."""

    @pytest.mark.parametrize("lang", ["en", "es"])
    def test_lists_supported_games_in_order(self, lang: str) -> None:
        """Games follow the enum order, whatever the set order."""
        message = game_block_message(schema=GAME_SCHEMA, lang=lang)

        assert "Foxhole / Anvil" in message
        assert "{games}" not in message

    def test_single_game(self) -> None:
        """A one-game cog names just that game."""
        assert "Foxhole." in game_block_message(schema=FOXHOLE_SCHEMA, lang="en")


class TestApplyGameChange:
    """Saving the game switches off every enabled cog that doesn't support it."""

    @pytest.mark.parametrize(
        ("cog_name", "keys", "game"),
        [
            ("free_cog", [GAME_KEY], Game.NONE),
            (BOT_COG_NAME, ["admin_roles"], Game.NONE),
            (BOT_COG_NAME, [GAME_KEY], Game.FOXHOLE),
        ],
    )
    async def test_does_nothing_when_every_cog_fits(
        self,
        schema_service: ConfigSchemaService,
        session: MagicMock,
        cog_name: str,
        keys: list[str],
        game: Game,
    ) -> None:
        """Other cogs, other keys and a game every cog supports leave them alone."""
        service = _config_service(game=game, enabled={"game_cog": True, "foxhole_cog": True})

        result = await _apply(
            schema_service=schema_service,
            session=session,
            service=service,
            cog_name=cog_name,
            keys=keys,
        )

        assert result.disabled_cogs == []
        assert result.errors == []
        service.set_cog_enabled.assert_not_called()

    async def test_anvil_disables_foxhole_only_cogs(
        self, schema_service: ConfigSchemaService, session: MagicMock
    ) -> None:
        """Cogs that support Anvil stay on."""
        service = _config_service(
            game=Game.ANVIL, enabled={"game_cog": True, "foxhole_cog": True, "free_cog": True}
        )

        result = await _apply(schema_service=schema_service, session=session, service=service)

        assert result.disabled_cogs == ["foxhole_cog"]
        service.set_cog_enabled.assert_awaited_once_with(
            guild_id=GUILD_ID, cog_name="foxhole_cog", enabled=False
        )

    async def test_none_disables_enabled_game_cogs(
        self, schema_service: ConfigSchemaService, session: MagicMock
    ) -> None:
        """Enabled game cogs go off and get notified; disabled and free cogs are untouched."""
        service = _config_service(
            game=Game.NONE, enabled={"game_cog": True, "foxhole_cog": False, "free_cog": True}
        )
        notify = AsyncMock(return_value=None)

        result = await _apply(
            schema_service=schema_service,
            session=session,
            service=service,
            keys=["admin_roles", GAME_KEY],
            notify=notify,
        )

        assert result.disabled_cogs == ["game_cog"]
        assert result.errors == []
        service.set_cog_enabled.assert_awaited_once_with(
            guild_id=GUILD_ID, cog_name="game_cog", enabled=False
        )
        session.commit.assert_awaited()
        assert notify.await_args.kwargs["cog_name"] == "game_cog"
        assert notify.await_args.kwargs["enabled"] is False

    async def test_collects_apply_errors(
        self, schema_service: ConfigSchemaService, session: MagicMock
    ) -> None:
        """A cog that fails to stop is still saved as disabled and the error is reported."""
        service = _config_service(game=Game.NONE, enabled={"game_cog": True, "foxhole_cog": True})
        errors_by_cog: dict[str, str | None] = {"game_cog": "boom", "foxhole_cog": None}

        async def notify(**kwargs: Any) -> str | None:
            return errors_by_cog[kwargs["cog_name"]]

        result = await _apply(
            schema_service=schema_service, session=session, service=service, notify=notify
        )

        assert result.disabled_cogs == ["game_cog", "foxhole_cog"]
        assert result.errors == ["boom"]
