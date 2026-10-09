"""Tests for the bot-wide guild settings schema and its translations."""

import json
from pathlib import Path
from typing import Any

import pytest

from discord_bot.bot import BOT_CONFIG_SCHEMA
from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.enums.game import Game
from discord_bot.i18n import I18nService

LOCALES_DIR = Path("discord_bot/i18n/locales")


def _load_bot_block(lang: str) -> dict[str, Any]:
    """Load the bot translation block from a locale file.

    Args:
        lang (str): Language code

    Returns:
        dict[str, Any]: The cogs.bot block, empty if missing
    """
    with open(LOCALES_DIR / f"{lang}.json", encoding="utf-8") as f:
        data = json.load(f)
    block: dict[str, Any] = data.get("cogs", {}).get("bot", {})
    return block


class TestGameOption:
    """The game the guild plays, next to the admin roles."""

    def test_game_option_is_a_choice_of_every_game(self) -> None:
        """Every Game value can be picked, in enum order."""
        option = BOT_CONFIG_SCHEMA.get_option("game")

        assert option is not None
        assert option.option_type == ConfigOptionType.TEXT_CHOICE
        assert [value for _label, value in option.choices or []] == list(Game)

    def test_game_defaults_to_foxhole(self) -> None:
        """Existing guilds keep today's Foxhole behaviour without reconfiguring."""
        assert BOT_CONFIG_SCHEMA.get_default_values()["game"] == Game.FOXHOLE

    def test_admin_roles_still_present(self) -> None:
        """Adding the game does not drop who can manage the bot."""
        assert BOT_CONFIG_SCHEMA.get_option("admin_roles") is not None


class TestLocaleCompleteness:
    """The bot settings must be translated in every supported language."""

    @pytest.mark.parametrize("lang", list(I18nService.SUPPORTED_LANGUAGES))
    def test_all_options_and_choices_translated(self, lang: str) -> None:
        """Every option and choice label has a translation."""
        options = _load_bot_block(lang).get("options", {})

        for option in BOT_CONFIG_SCHEMA.options:
            assert options.get(option.key, {}).get("name"), f"{option.key} missing in {lang}"
            assert options[option.key].get("description"), f"{option.key} missing in {lang}"
            for label, _value in option.choices or []:
                assert label in options[option.key].get("choices", {}), (
                    f"choice '{label}' missing in {lang}"
                )
