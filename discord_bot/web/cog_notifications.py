"""Propagate committed dashboard changes to the running cogs."""

import logging

from fastapi import Request

logger = logging.getLogger(__name__)


def cog_apply_error(*, cog_name: str, callback: str, error: Exception) -> str:
    """Log a failed cog callback and build the message shown in the dashboard.

    The change is already committed at this point, so the message makes clear
    that the value was saved but the bot could not apply it yet.

    Args:
        cog_name (str): Cog name
        callback (str): Name of the cog method that raised
        error (Exception): Exception raised by the callback

    Returns:
        str: User-facing error message
    """
    logger.error(f"Error in {callback} of {cog_name}: {error}", exc_info=error)
    return (
        f"Saved, but the bot could not apply the change: {error}. "
        "It will be retried when the bot restarts; check the bot logs for details."
    )


async def notify_cog_config_changed(
    request: Request, guild_id: int, cog_name: str, keys: list[str]
) -> str | None:
    """Notify a cog that configurations changed.

    If the cog implements the `on_config_changed` method, it will be called with
    the guild_id and the keys that changed. The cog decides what to do.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        keys (list[str]): List of configuration keys that changed

    Returns:
        str | None: Error message when the cog failed to apply the change, else None
    """
    bot = request.app.state.bot
    if not bot:
        return None

    guild = bot.get_guild(guild_id)
    if not guild:
        return None

    # Find the cog by name (convert snake_case to CamelCase + Cog)
    # For example: "verification" -> "VerificationCog"
    cog_class_name = cog_name.title().replace("_", "") + "Cog"
    cog = bot.get_cog(cog_class_name)

    if not cog:
        return None

    try:
        await cog.on_config_changed(guild=guild, keys=keys)
    except Exception as e:
        return cog_apply_error(cog_name=cog_name, callback="on_config_changed", error=e)
    return None


async def notify_cog_toggled(
    request: Request, guild_id: int, cog_name: str, enabled: bool
) -> str | None:
    """Notify a cog that it was enabled or disabled.

    If the cog implements the `on_cog_toggled` method, it will be called with
    the guild and the new state.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        enabled (bool): True if enabled, False if disabled

    Returns:
        str | None: Error message when the cog failed to apply the change, else None
    """
    bot = request.app.state.bot
    if not bot:
        return None

    guild = bot.get_guild(guild_id)
    if not guild:
        return None

    cog_class_name = cog_name.title().replace("_", "") + "Cog"
    cog = bot.get_cog(cog_class_name)

    if not cog:
        return None

    try:
        await cog.on_cog_toggled(guild=guild, enabled=enabled)
    except Exception as e:
        return cog_apply_error(cog_name=cog_name, callback="on_cog_toggled", error=e)
    return None
