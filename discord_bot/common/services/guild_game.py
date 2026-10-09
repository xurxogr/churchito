"""Find the cogs that don't support the game a guild plays."""

from discord_bot.common.enums.game import Game
from discord_bot.common.services.config_schema_service import ConfigSchemaService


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
