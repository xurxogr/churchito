"""Tests for reading the guild's game and the games each cog supports."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.bot import BOT_CONFIG_SCHEMA
from discord_bot.common.enums.game import DEFAULT_GAME, Game
from discord_bot.common.models.guild_config import GuildConfig
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.services.config_schema_service import ConfigSchemaService
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.guild_game import (
    BOT_COG_NAME,
    GAME_KEY,
    cogs_unsupported_by,
    get_guild_game,
)
from discord_bot.purge.config import PURGE_CONFIG_SCHEMA
from discord_bot.stockpile.config import STOCKPILE_CONFIG_SCHEMA
from discord_bot.verification.config import VERIFICATION_CONFIG_SCHEMA
from discord_bot.wars.config import WARS_CONFIG_SCHEMA

GUILD_ID = 111222333


@pytest.fixture
def schema_service() -> ConfigSchemaService:
    """Schema service with the bot schema registered.

    Returns:
        ConfigSchemaService: Schema service
    """
    service = ConfigSchemaService()
    service.register_schema(BOT_CONFIG_SCHEMA)
    return service


class TestGetGuildGame:
    """The game comes from the bot settings, with a safe fallback."""

    def test_bot_schema_uses_the_shared_names(self) -> None:
        """The helper reads the same cog and key the dashboard writes."""
        assert BOT_CONFIG_SCHEMA.cog_name == BOT_COG_NAME
        option = BOT_CONFIG_SCHEMA.get_option(GAME_KEY)
        assert option is not None
        assert option.default == DEFAULT_GAME

    async def test_returns_default_when_not_set(
        self, test_session: AsyncSession, schema_service: ConfigSchemaService
    ) -> None:
        """A guild that never chose a game keeps the default."""
        config_service = ConfigService(test_session, schema_service=schema_service)

        game = await get_guild_game(config_service=config_service, guild_id=GUILD_ID)

        assert game == DEFAULT_GAME

    @pytest.mark.parametrize("stored", list(Game))
    async def test_returns_stored_game(
        self, test_session: AsyncSession, schema_service: ConfigSchemaService, stored: Game
    ) -> None:
        """The stored value is parsed into the enum."""
        test_session.add(
            GuildConfig(guild_id=GUILD_ID, cog_name=BOT_COG_NAME, key=GAME_KEY, value=stored.value)
        )
        await test_session.flush()
        config_service = ConfigService(test_session, schema_service=schema_service)

        game = await get_guild_game(config_service=config_service, guild_id=GUILD_ID)

        assert game == stored

    async def test_unknown_value_falls_back_to_default(
        self, test_session: AsyncSession, schema_service: ConfigSchemaService
    ) -> None:
        """A value no Game member matches never breaks the caller."""
        test_session.add(
            GuildConfig(guild_id=GUILD_ID, cog_name=BOT_COG_NAME, key=GAME_KEY, value="tetris")
        )
        await test_session.flush()
        config_service = ConfigService(test_session, schema_service=schema_service)

        game = await get_guild_game(config_service=config_service, guild_id=GUILD_ID)

        assert game == DEFAULT_GAME

    async def test_missing_schema_falls_back_to_default(self, test_session: AsyncSession) -> None:
        """Without the bot schema there is no default to read, so use the constant."""
        config_service = ConfigService(test_session, schema_service=ConfigSchemaService())

        game = await get_guild_game(config_service=config_service, guild_id=GUILD_ID)

        assert game == DEFAULT_GAME


class TestCogGames:
    """Which games each cog works for."""

    @pytest.mark.parametrize(
        ("schema", "games"),
        [
            (VERIFICATION_CONFIG_SCHEMA, {Game.FOXHOLE, Game.ANVIL}),
            (WARS_CONFIG_SCHEMA, {Game.FOXHOLE, Game.ANVIL}),
            (STOCKPILE_CONFIG_SCHEMA, {Game.FOXHOLE}),
            (PURGE_CONFIG_SCHEMA, set()),
            (BOT_CONFIG_SCHEMA, set()),
        ],
    )
    def test_declared_games(self, schema: CogConfigSchema, games: set[Game]) -> None:
        """Verification and wars need a game, stockpile is Foxhole only, purge is free."""
        assert schema.games == games

    @pytest.mark.parametrize(
        ("game", "expected"), [(Game.NONE, False), (Game.FOXHOLE, True), (Game.ANVIL, False)]
    )
    def test_supports_game_with_restriction(self, game: Game, expected: bool) -> None:
        """A restricted cog supports only its games."""
        assert STOCKPILE_CONFIG_SCHEMA.supports_game(game) is expected

    @pytest.mark.parametrize("game", list(Game))
    def test_supports_game_without_restriction(self, game: Game) -> None:
        """An unrestricted cog supports every game, including none."""
        assert PURGE_CONFIG_SCHEMA.supports_game(game) is True

    @pytest.mark.parametrize(
        ("game", "expected"),
        [
            (Game.NONE, ["wars", "stockpile", "verification"]),
            (Game.FOXHOLE, []),
            (Game.ANVIL, ["stockpile"]),
        ],
    )
    def test_cogs_unsupported_by(self, game: Game, expected: list[str]) -> None:
        """Only the registered cogs that don't support the game, in registration order."""
        service = ConfigSchemaService()
        for schema in (
            BOT_CONFIG_SCHEMA,
            WARS_CONFIG_SCHEMA,
            PURGE_CONFIG_SCHEMA,
            STOCKPILE_CONFIG_SCHEMA,
            VERIFICATION_CONFIG_SCHEMA,
        ):
            service.register_schema(schema)

        assert cogs_unsupported_by(schema_service=service, game=game) == expected


class TestGameDisplayName:
    """Names shown to users."""

    def test_display_names(self) -> None:
        """Title case of the stored value."""
        assert [game.display_name for game in Game] == ["None", "Foxhole", "Anvil"]
