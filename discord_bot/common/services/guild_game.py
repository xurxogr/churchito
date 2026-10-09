"""Read the game a guild plays and find the cogs that don't support it."""

import logging

from discord_bot.common.enums.game import DEFAULT_GAME, Game
from discord_bot.common.services.config_schema_service import ConfigSchemaService
from discord_bot.common.services.config_service import ConfigService

logger = logging.getLogger(__name__)

# Where the dashboard stores the game: the bot settings
BOT_COG_NAME = "bot"
GAME_KEY = "game"


async def get_guild_game(*, config_service: ConfigService, guild_id: int) -> Game:
    """Get the game a guild plays.

    Args:
        config_service (ConfigService): Config service bound to a session
        guild_id (int): Guild ID

    Returns:
        Game: The stored game, or the default when unset or unknown
    """
    value = await config_service.get_value(guild_id=guild_id, cog_name=BOT_COG_NAME, key=GAME_KEY)
    if value is None:
        return DEFAULT_GAME
    try:
        return Game(value)
    except ValueError:
        logger.warning(f"Guild {guild_id} has an unknown game {value!r}; using {DEFAULT_GAME}")
        return DEFAULT_GAME


def cogs_unsupported_by(*, schema_service: ConfigSchemaService, game: Game) -> list[str]:
    """List the registered cogs that cannot run in a guild playing ``game``.

    Args:
        schema_service (ConfigSchemaService): Schema service
        game (Game): Game the guild plays

    Returns:
        list[str]: Cog names, in registration order
    """
    return [
        cog_name
        for cog_name, schema in schema_service.get_all_schemas().items()
        if not schema.supports_game(game)
    ]
