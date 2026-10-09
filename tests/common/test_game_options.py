"""Tests for configuration options whose visibility or choices depend on the game."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.bot import BOT_CONFIG_SCHEMA
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.faction import Faction
from discord_bot.common.enums.game import BOT_COG_NAME, GAME_KEY, Game
from discord_bot.common.models.guild_config import GuildConfig
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.common.services.config_schema_service import ConfigSchemaService
from discord_bot.common.services.config_service import ConfigService
from discord_bot.verification.config import VERIFICATION_CONFIG_SCHEMA
from discord_bot.verification.enums import ConfigKey

GUILD_ID = 444555666

PLAIN = ConfigOption(key="plain", name="Plain", option_type=ConfigOptionType.STRING, default="x")
FOXHOLE_ONLY = ConfigOption(
    key="shard",
    name="Shard",
    option_type=ConfigOptionType.TEXT_CHOICE,
    choices=[("LIVE", "LIVE")],
    default="",
    games=frozenset({Game.FOXHOLE}),
)
PER_GAME = ConfigOption(
    key="faction",
    name="Faction",
    option_type=ConfigOptionType.TEXT_CHOICE,
    choices=[("A", "a"), ("B", "b"), ("C", "c")],
    choices_by_game={Game.FOXHOLE: [("A", "a"), ("B", "b")], Game.ANVIL: [("C", "c")]},
    default="",
)
SCHEMA = CogConfigSchema(
    cog_name="game_cog", display_name="Game cog", options=[PLAIN, FOXHOLE_ONLY, PER_GAME]
)


class TestOptionForGame:
    """An option resolved for the guild's game."""

    @pytest.mark.parametrize("game", list(Game))
    def test_unrestricted_option_is_unchanged(self, game: Game) -> None:
        """Options without game data look the same for every game."""
        assert PLAIN.for_game(game) == PLAIN

    @pytest.mark.parametrize(("game", "shown"), [(Game.FOXHOLE, True), (Game.ANVIL, False)])
    def test_games_restriction_hides_the_option(self, game: Game, shown: bool) -> None:
        """An option limited to some games does not exist for the others."""
        assert (FOXHOLE_ONLY.for_game(game) is not None) is shown

    @pytest.mark.parametrize(
        ("game", "choices"),
        [(Game.FOXHOLE, [("A", "a"), ("B", "b")]), (Game.ANVIL, [("C", "c")])],
    )
    def test_choices_follow_the_game(self, game: Game, choices: list[tuple[str, str]]) -> None:
        """The choices are the game's own."""
        resolved = PER_GAME.for_game(game)
        assert resolved is not None
        assert resolved.choices == choices

    @pytest.mark.parametrize(
        ("game", "placeholders"),
        [(Game.FOXHOLE, ["name", "shard"]), (Game.ANVIL, ["name"])],
    )
    def test_placeholders_follow_the_game(self, game: Game, placeholders: list[str]) -> None:
        """Placeholders limited to some games are not listed for the others."""
        option = PLAIN.model_copy(
            update={
                "placeholders": ["name", "shard"],
                "placeholder_games": {"shard": frozenset({Game.FOXHOLE})},
            }
        )

        resolved = option.for_game(game)

        assert resolved is not None
        assert resolved.placeholders == placeholders
        assert option.placeholders == ["name", "shard"]

    def test_game_without_choices_hides_the_option(self) -> None:
        """A choice option with nothing to choose for the game is not shown."""
        assert PER_GAME.for_game(Game.NONE) is None

    def test_resolving_does_not_mutate_the_schema(self) -> None:
        """The shared schema option keeps every choice."""
        PER_GAME.for_game(Game.ANVIL)
        assert PER_GAME.choices == [("A", "a"), ("B", "b"), ("C", "c")]

    def test_resolved_option_rejects_another_games_choice(self) -> None:
        """Validation against the resolved option only accepts the game's choices."""
        resolved = PER_GAME.for_game(Game.ANVIL)
        assert resolved is not None
        assert resolved.validate_value("a")[0] is False
        assert resolved.validate_value("c") == (True, None)

    @pytest.mark.parametrize(
        ("option", "expected"), [(PLAIN, False), (FOXHOLE_ONLY, True), (PER_GAME, True)]
    )
    def test_depends_on_game(self, option: ConfigOption, expected: bool) -> None:
        """Only options with game data depend on the game."""
        assert option.depends_on_game is expected


class TestSchemaForGame:
    """The schema's options and effective values for a game."""

    def test_options_for_game_skips_hidden_and_resolves_choices(self) -> None:
        """Anvil drops the Foxhole-only option and keeps its own faction choices."""
        options = SCHEMA.options_for_game(Game.ANVIL)

        assert [option.key for option in options] == ["plain", "faction"]
        assert options[1].choices == [("C", "c")]

    def test_game_dependent_keys(self) -> None:
        """The keys whose value can change with the game."""
        assert SCHEMA.game_dependent_keys == frozenset({"shard", "faction"})

    def test_effective_config_keeps_valid_values(self) -> None:
        """Values valid for the game pass through."""
        config = {"plain": "y", "shard": "LIVE", "faction": "b"}

        assert SCHEMA.effective_config(config=config, game=Game.FOXHOLE) == config

    def test_effective_config_resets_hidden_and_foreign_values(self) -> None:
        """A hidden option and another game's choice fall back to the default."""
        config = {"plain": "y", "shard": "LIVE", "faction": "b"}

        effective = SCHEMA.effective_config(config=config, game=Game.ANVIL)

        assert effective == {"plain": "y", "shard": "", "faction": ""}
        assert config["faction"] == "b"  # The input is not mutated

    def test_effective_config_resets_legacy_choices(self) -> None:
        """A value no longer offered (e.g. an old shard) counts as none."""
        effective = SCHEMA.effective_config(config={"shard": "ABLE"}, game=Game.FOXHOLE)

        assert effective["shard"] == ""

    def test_effective_config_leaves_plain_options_alone(self) -> None:
        """Options that don't depend on the game are never touched."""
        assert SCHEMA.effective_config(config={"plain": "z"}, game=Game.NONE)["plain"] == "z"


class TestVerificationGameOptions:
    """Faction follows the game; the shard is Foxhole-only and only LIVE."""

    @pytest.mark.parametrize("game", [Game.FOXHOLE, Game.ANVIL])
    def test_faction_choices_follow_the_game(self, game: Game) -> None:
        """Each game offers its own factions."""
        option = VERIFICATION_CONFIG_SCHEMA.get_option(ConfigKey.VERIFICATION_FACTION)
        assert option is not None
        resolved = option.for_game(game)
        assert resolved is not None
        assert resolved.choices == [(f.value, f.api_value) for f in Faction.for_game(game)]

    def test_shard_is_none_or_live_on_foxhole(self) -> None:
        """Only LIVE remains; the empty value means no shard check."""
        option = VERIFICATION_CONFIG_SCHEMA.get_option(ConfigKey.VERIFICATION_SHARD)
        assert option is not None
        resolved = option.for_game(Game.FOXHOLE)
        assert resolved is not None
        assert resolved.choices == [("LIVE", "LIVE")]
        assert resolved.default == ""

    @pytest.mark.parametrize(
        "key", [ConfigKey.VERIFICATION_SHARD, ConfigKey.AUTO_REJECT_WRONG_SHARD]
    )
    def test_shard_options_hidden_on_anvil(self, key: ConfigKey) -> None:
        """Anvil has no shards, so neither option is shown."""
        option = VERIFICATION_CONFIG_SCHEMA.get_option(key)
        assert option is not None
        assert option.for_game(Game.ANVIL) is None


class TestConfigServiceGame:
    """Reading the game and applying it to a cog's configuration."""

    @pytest.fixture
    def config_service(self, test_session: AsyncSession) -> ConfigService:
        """Config service knowing the bot schema and the test schema.

        Args:
            test_session (AsyncSession): Database session

        Returns:
            ConfigService: Service bound to the session
        """
        schema_service = ConfigSchemaService()
        schema_service.register_schema(BOT_CONFIG_SCHEMA)
        schema_service.register_schema(SCHEMA)
        return ConfigService(test_session, schema_service=schema_service)

    async def _store(self, session: AsyncSession, cog_name: str, key: str, value: str) -> None:
        session.add(GuildConfig(guild_id=GUILD_ID, cog_name=cog_name, key=key, value=value))
        await session.flush()

    async def test_get_all_config_applies_the_game(
        self, test_session: AsyncSession, config_service: ConfigService
    ) -> None:
        """Anvil blanks the stored Foxhole shard and faction."""
        await self._store(session=test_session, cog_name=BOT_COG_NAME, key=GAME_KEY, value="anvil")
        await self._store(session=test_session, cog_name="game_cog", key="shard", value="LIVE")
        await self._store(session=test_session, cog_name="game_cog", key="faction", value="a")

        config = await config_service.get_all_config(guild_id=GUILD_ID, cog_name="game_cog")

        assert config["shard"] == ""
        assert config["faction"] == ""

    async def test_get_all_config_keeps_values_valid_for_the_game(
        self, test_session: AsyncSession, config_service: ConfigService
    ) -> None:
        """With the default game (Foxhole) the stored values stay."""
        await self._store(session=test_session, cog_name="game_cog", key="shard", value="LIVE")
        await self._store(session=test_session, cog_name="game_cog", key="faction", value="a")

        config = await config_service.get_all_config(guild_id=GUILD_ID, cog_name="game_cog")

        assert config["shard"] == "LIVE"
        assert config["faction"] == "a"
