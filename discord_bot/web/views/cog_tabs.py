"""Sidebar tabs of the guild configuration page."""

from typing import Any

from discord_bot.common.enums.game import BOT_COG_NAME, Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.i18n import get_i18n_service


def _translated(*, key: str, fallback: str, lang: str) -> str:
    """Translate a key, falling back when no translation exists.

    Args:
        key (str): Translation key
        fallback (str): Text used when the key is not translated
        lang (str): Language code

    Returns:
        str: Translated text or the fallback
    """
    text = get_i18n_service().translate(key, lang)
    return fallback if text == key else text


def build_cog_tabs(
    *,
    schemas: dict[str, CogConfigSchema],
    enabled_cogs: dict[str, bool],
    game: Game,
    lang: str,
) -> list[dict[str, Any]]:
    """Tabs for the cogs the guild can use, the bot first and the rest by translated name.

    Cogs restricted to games the guild doesn't play are left out, so their
    settings never show up on the dashboard.

    Args:
        schemas (dict[str, CogConfigSchema]): Registered schemas by cog name
        enabled_cogs (dict[str, bool]): Enabled state by cog name
        game (Game): Game the guild plays
        lang (str): Language code

    Returns:
        list[dict[str, Any]]: Rows with ``name``, ``display_name``, ``description``,
            ``icon``, ``enabled``, ``toggleable`` and ``options_count``
    """
    tabs = [
        {
            "name": cog_name,
            "display_name": _translated(
                key=f"cogs.{cog_name}.display_name", fallback=schema.display_name, lang=lang
            ),
            "description": _translated(
                key=f"cogs.{cog_name}.description", fallback=schema.description, lang=lang
            ),
            "icon": schema.icon or "⚙️",
            "enabled": enabled_cogs.get(cog_name, False),
            "toggleable": schema.toggleable,
            "options_count": len(schema.options),
        }
        for cog_name, schema in schemas.items()
        if schema.supports_game(game)
    ]
    tabs.sort(key=lambda tab: (tab["name"] != BOT_COG_NAME, tab["display_name"]))
    return tabs
