"""Keep cogs switched off while the guild plays a game they don't support."""

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.enums.game import BOT_COG_NAME, GAME_KEY, Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.common.services.config_schema_service import (
    ConfigSchemaService,
    get_config_schema_service,
)
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.guild_game import cogs_unsupported_by
from discord_bot.common.utils.keyed_locks import KeyedLocks
from discord_bot.i18n import get_i18n_service
from discord_bot.web.cog_notifications import notify_cog_config_changed, notify_cog_toggled

# Serialize toggles per (guild, cog): a double click would otherwise read the
# same state twice and apply the same flip (and its cog callback) two times
cog_toggle_locks = KeyedLocks()


class GameChangeResult(BaseModel):
    """Outcome of switching off the unsupported cogs after a game change."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    disabled_cogs: list[str] = Field(default_factory=list, description="Cogs switched off")
    errors: list[str] = Field(default_factory=list, description="Cogs that failed to stop")


async def game_for_schema(
    *, config_service: ConfigService, guild_id: int, schema: CogConfigSchema
) -> Game | None:
    """The guild's game, read only when the cog or its options depend on it.

    Args:
        config_service (ConfigService): Config service bound to a session
        guild_id (int): Guild ID
        schema (CogConfigSchema): Schema of the cog

    Returns:
        Game | None: The guild's game, or None for cogs the game doesn't affect
    """
    if not schema.games and not schema.game_dependent_keys:
        return None
    return await config_service.get_game(guild_id)


async def is_blocked_by_game(
    *, config_service: ConfigService, guild_id: int, schema: CogConfigSchema
) -> bool:
    """Whether a cog cannot be enabled because the guild plays a game it doesn't support.

    Args:
        config_service (ConfigService): Config service bound to a session
        guild_id (int): Guild ID
        schema (CogConfigSchema): Schema of the cog

    Returns:
        bool: True when the cog is restricted to games the guild doesn't play
    """
    game = await game_for_schema(config_service=config_service, guild_id=guild_id, schema=schema)
    return game is not None and not schema.supports_game(game)


def game_block_message(*, schema: CogConfigSchema, lang: str) -> str:
    """Explain which games a blocked cog needs.

    Args:
        schema (CogConfigSchema): Schema of the blocked cog
        lang (str): Language code

    Returns:
        str: Translated message naming the supported games in enum order
    """
    games = " / ".join(game.display_name for game in Game if game in schema.games)
    return get_i18n_service().translate("ui.messages.cog_requires_game", lang, games=games)


async def apply_game_change(
    *,
    request: Request,
    session: AsyncSession,
    config_service: ConfigService,
    guild_id: int,
    cog_name: str,
    keys: list[str],
) -> GameChangeResult:
    """Switch off the cogs that don't support the game just saved; reload the rest.

    Called after the settings were committed. Does nothing unless ``keys``
    include the bot's game. The enabled cogs tied to a game are told the game
    changed, so they drop cached settings and rebuild game-dependent commands.

    Args:
        request (Request): FastAPI request
        session (AsyncSession): Database session
        config_service (ConfigService): Config service bound to the session
        guild_id (int): Guild ID
        cog_name (str): Cog whose settings were saved
        keys (list[str]): Keys that were saved

    Returns:
        GameChangeResult: Cogs switched off and the errors of those that failed to apply it
    """
    if cog_name != BOT_COG_NAME or GAME_KEY not in keys:
        return GameChangeResult()
    game = await config_service.get_game(guild_id)

    schema_service = get_config_schema_service()
    disabled: list[str] = []
    errors: list[str] = []
    for unsupported in cogs_unsupported_by(schema_service=schema_service, game=game):
        async with cog_toggle_locks.acquire((guild_id, unsupported)):
            if not await config_service.is_cog_enabled(guild_id, unsupported):
                continue
            await config_service.set_cog_enabled(
                guild_id=guild_id, cog_name=unsupported, enabled=False
            )
            # Commit so the cog sees the change in its own session
            await session.commit()
            error = await notify_cog_toggled(
                request=request, guild_id=guild_id, cog_name=unsupported, enabled=False
            )
        disabled.append(unsupported)
        if error:
            errors.append(error)
    errors.extend(
        await _reload_game_cogs(
            request=request,
            config_service=config_service,
            schema_service=schema_service,
            guild_id=guild_id,
            game=game,
        )
    )
    return GameChangeResult(disabled_cogs=disabled, errors=errors)


async def _reload_game_cogs(
    *,
    request: Request,
    config_service: ConfigService,
    schema_service: ConfigSchemaService,
    guild_id: int,
    game: Game,
) -> list[str]:
    """Tell the enabled cogs tied to the game that it changed.

    Args:
        request (Request): FastAPI request
        config_service (ConfigService): Config service bound to the session
        schema_service (ConfigSchemaService): Schema service
        guild_id (int): Guild ID
        game (Game): Game just saved

    Returns:
        list[str]: Errors of the cogs that failed to reload
    """
    errors: list[str] = []
    for cog_name, schema in schema_service.get_all_schemas().items():
        if not schema.supports_game(game) or not (schema.games or schema.game_dependent_keys):
            continue
        if not await config_service.is_cog_enabled(guild_id, cog_name):
            continue
        error = await notify_cog_config_changed(
            request=request,
            guild_id=guild_id,
            cog_name=cog_name,
            keys=[GAME_KEY, *sorted(schema.game_dependent_keys)],
        )
        if error:
            errors.append(error)
    return errors
