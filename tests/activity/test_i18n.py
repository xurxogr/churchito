"""Tests for activity translations in the web panel locales."""

import json
from pathlib import Path
from typing import Any

import pytest

from discord_bot.activity.config import ACTIVITY_CONFIG_SCHEMA, COG_NAME
from discord_bot.activity.enums import ConfigKey
from discord_bot.i18n import I18nService
from discord_bot.i18n.schema_translator import SchemaTranslator

LOCALES_DIR = Path("discord_bot/i18n/locales")


def _load_cog_block(lang: str) -> dict[str, Any]:
    """Load the activity translation block from a locale file.

    Args:
        lang (str): Language code

    Returns:
        dict[str, Any]: The cogs.activity block, empty if missing
    """
    with open(LOCALES_DIR / f"{lang}.json", encoding="utf-8") as f:
        data = json.load(f)
    block: dict[str, Any] = data.get("cogs", {}).get(COG_NAME, {})
    return block


class TestLocaleCompleteness:
    """The activity cog must be translated in every supported language."""

    @pytest.mark.parametrize("lang", list(I18nService.SUPPORTED_LANGUAGES))
    def test_cog_block_exists(self, lang: str) -> None:
        """Each locale file has a cogs.activity block."""
        block = _load_cog_block(lang)

        assert block, f"cogs.{COG_NAME} missing in {lang}.json"
        assert block.get("display_name")
        assert block.get("description")

    @pytest.mark.parametrize("lang", list(I18nService.SUPPORTED_LANGUAGES))
    def test_all_options_groups_and_columns_translated(self, lang: str) -> None:
        """Every option, group, column and choice label has a translation."""
        block = _load_cog_block(lang)
        options = block.get("options", {})
        groups = block.get("groups", {})
        columns = block.get("columns", {})

        for option in ACTIVITY_CONFIG_SCHEMA.options:
            assert options.get(option.key, {}).get("name"), f"{option.key} missing in {lang}"
            assert options[option.key].get("description"), f"{option.key} missing in {lang}"
            if option.group:
                assert option.group in groups, f"group '{option.group}' missing in {lang}"
            for column in option.columns or []:
                assert column["key"] in columns, f"column {column['key']} missing in {lang}"
            for label, _value in option.choices or []:
                assert label in options[option.key].get("choices", {}), (
                    f"choice '{label}' missing in {lang}"
                )


class TestSchemaTranslation:
    """The schema translator must produce Spanish labels for the panel."""

    def test_schema_translates_to_spanish(self) -> None:
        """Display name, the removal choices and the table columns come out in Spanish."""
        result = SchemaTranslator().translate_schema(ACTIVITY_CONFIG_SCHEMA, "es")

        assert result["display_name"] == "Actividad"
        removal = next(opt for opt in result["options"] if opt["key"] == ConfigKey.ROLE_REMOVAL)
        assert [label for label, _value in removal["choices"]] == [
            "Nunca",
            "Al terminar la guerra",
            "Al empezar la siguiente guerra",
        ]
        rules = next(opt for opt in result["options"] if opt["key"] == ConfigKey.ROLE_RULES)
        assert [col["name"] for col in rules["columns"]] == [
            "Etiqueta",
            "Horas mínimas",
            "Rol a otorgar",
        ]
