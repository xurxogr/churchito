"""Cog configuration schema."""

import copy
from typing import Any

from pydantic import BaseModel, Field

from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.config_option import ConfigOption


class CogConfigSchema(BaseModel):
    """Complete configuration schema for a cog.

    This model represents the configuration schema of a cog,
    including cog metadata and the list of configurable options.
    """

    cog_name: str = Field(description="Unique identifier for the cog")
    display_name: str = Field(description="Human-readable name to display in the UI")
    description: str = Field(default="", description="Description of the cog")
    icon: str = Field(default="", description="Emoji or icon to display in the UI")
    toggleable: bool = Field(default=True, description="Whether the cog can be enabled/disabled")
    games: frozenset[Game] = Field(
        default_factory=frozenset,
        description="Games the cog works for; empty means any game, or none",
    )
    options: list[ConfigOption] = Field(
        default_factory=list, description="List of configurable options"
    )
    config_validator: Any = Field(
        default=None,
        exclude=True,
        description=(
            "Optional callable (config) -> str | None checking options against each other, "
            "run on the stored configuration merged with the values being saved"
        ),
    )
    config_validator_keys: frozenset[str] = Field(
        default_factory=frozenset,
        description="Options checked by config_validator; saving any of them runs it",
    )

    def get_option(self, key: str) -> ConfigOption | None:
        """Get a configuration option by its key.

        Args:
            key (str): Key of the option to find

        Returns:
            ConfigOption | None: The option if it exists, None otherwise
        """
        for option in self.options:
            if option.key == key:
                return option
        return None

    def supports_game(self, game: Game) -> bool:
        """Whether the cog can run in a guild that plays ``game``.

        Args:
            game (Game): Game the guild plays

        Returns:
            bool: True when the cog has no game restriction or lists the game
        """
        return not self.games or game in self.games

    def options_for_game(self, game: Game) -> list[ConfigOption]:
        """The options a guild playing ``game`` sees, with that game's choices.

        Args:
            game (Game): Game the guild plays

        Returns:
            list[ConfigOption]: Resolved options, in schema order
        """
        resolved = (option.for_game(game) for option in self.options)
        return [option for option in resolved if option is not None]

    @property
    def game_dependent_keys(self) -> frozenset[str]:
        """Keys of the options whose visibility or choices change with the game.

        Returns:
            frozenset[str]: Option keys
        """
        return frozenset(option.key for option in self.options if option.depends_on_game)

    def effective_config(self, *, config: dict[str, Any], game: Game) -> dict[str, Any]:
        """Apply the guild's game to a configuration.

        Options that don't apply to the game, and choices the game no longer
        offers (another game's faction, a retired shard), fall back to the
        default so the cog never acts on them. The stored values are kept, so
        switching back to the previous game restores them.

        Args:
            config (dict[str, Any]): Configuration merged with defaults
            game (Game): Game the guild plays

        Returns:
            dict[str, Any]: New configuration; the input is not mutated
        """
        effective = dict(config)
        for option in self.options:
            if not option.depends_on_game or option.key not in config:
                continue
            resolved = option.for_game(game)
            value = config[option.key]
            offered = [choice[1] for choice in resolved.choices or []] if resolved else []
            if resolved is None or (resolved.choices and value != "" and value not in offered):
                effective[option.key] = copy.deepcopy(option.default)
        return effective

    def get_default_values(self) -> dict[str, object]:
        """Get a dictionary with default values for all options.

        Returns:
            dict[str, object]: Dictionary with key -> default_value
        """
        return {option.key: copy.deepcopy(option.default) for option in self.options}
