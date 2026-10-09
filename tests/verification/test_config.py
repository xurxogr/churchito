"""Tests for discord_bot/verification/config.py."""

import pytest

from discord_bot.common.enums.faction import Faction
from discord_bot.common.enums.game import Game
from discord_bot.verification.config import (
    COG_NAME,
    VERIFICATION_CONFIG_SCHEMA,
)
from discord_bot.verification.enums import ConfigKey


class TestCogName:
    """Tests for COG_NAME."""

    def test_cog_name_value(self) -> None:
        """Test that the cog name is correct."""
        assert COG_NAME == "verification"


class TestVerificationConfigSchema:
    """Tests for VERIFICATION_CONFIG_SCHEMA."""

    def test_schema_cog_name(self) -> None:
        """Test cog name in the schema."""
        assert VERIFICATION_CONFIG_SCHEMA.cog_name == "verification"

    def test_schema_display_name(self) -> None:
        """Test display name."""
        assert VERIFICATION_CONFIG_SCHEMA.display_name == "Verification"

    def test_schema_has_icon(self) -> None:
        """Test that the schema has an icon."""
        assert VERIFICATION_CONFIG_SCHEMA.icon is not None
        assert VERIFICATION_CONFIG_SCHEMA.icon == "✅"

    def test_schema_has_options(self) -> None:
        """Test that the schema has options."""
        assert len(VERIFICATION_CONFIG_SCHEMA.options) > 0

    def test_faction_choices_come_from_the_enum(self) -> None:
        """Every faction is a valid stored value, kept in the API spelling."""
        option = next(
            opt
            for opt in VERIFICATION_CONFIG_SCHEMA.options
            if opt.key == ConfigKey.VERIFICATION_FACTION
        )

        assert option.choices == [(faction.value, faction.api_value) for faction in Faction]
        assert ("Warden", "warden") in option.choices
        assert ("Pagans", "pagans") in option.choices

    def test_schema_has_verification_enabled_option(self) -> None:
        """Test that verification enabled option exists."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "verification_enabled" in keys

    def test_schema_has_verification_channel_option(self) -> None:
        """Test that verification channel option exists."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "verification_channel" in keys

    def test_schema_has_mod_channel_option(self) -> None:
        """Test that moderation channel option exists."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "mod_notification_channel" in keys

    def test_schema_has_mod_roles_option(self) -> None:
        """Test that moderator roles option exists."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "mod_roles" in keys

    def test_schema_has_regular_roles_options(self) -> None:
        """Test that regular verification role options exist."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "regular_roles_add" in keys
        assert "regular_roles_remove" in keys

    def test_schema_has_ally_roles_options(self) -> None:
        """Test that ally verification role options exist."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "ally_roles_add" in keys
        assert "ally_roles_remove" in keys

    def test_schema_has_rejection_reason_options(self) -> None:
        """Test that rejection reason options exist."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "reject_wrong_captures" in keys
        assert "reject_name_mismatch" in keys
        assert "reject_has_regiment" in keys
        assert "reject_time_diff" in keys
        assert "reject_wrong_shard" in keys
        assert "reject_wrong_faction" in keys

    def test_schema_has_status_options(self) -> None:
        """Test that status options exist."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "status_awaiting_screenshots" in keys
        assert "status_pending_review" in keys
        assert "status_approved" in keys
        assert "status_rejected" in keys

    def test_schema_has_message_template_options(self) -> None:
        """Test that message template options exist."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "verification_panel_message" in keys
        assert "dm_instructions_message" in keys
        assert "dm_instructions_ally_message" in keys
        # mod_message_template was replaced by configurable embeds
        assert "mod_embed_regular" in keys
        assert "mod_embed_ally" in keys

    def test_schema_has_api_verification_options(self) -> None:
        """Test that API verification options exist."""
        # Note: api_url and api_key are in global settings, not per-guild config
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "verification_faction" in keys
        assert "verification_shard" in keys
        assert "verification_time_diff" in keys
        assert "verification_automatic" in keys
        assert "verification_match_name" in keys
        assert "player_info_sections" in keys

    def test_schema_has_steam_profile_options(self) -> None:
        """Test that Steam profile options exist."""
        keys = [opt.key for opt in VERIFICATION_CONFIG_SCHEMA.options]
        assert "steam_profile_required_regular" in keys
        assert "steam_profile_required_ally" in keys
        assert "steam_profile_request_message" in keys
        assert "screenshots_received_awaiting_steam_message" in keys
        assert "steam_url_received_message" in keys
        assert "invalid_steam_url_message" in keys
        assert "auto_reject_steam_private" in keys
        assert "reject_steam_private" in keys

    def test_steam_profile_options_grouped_together(self) -> None:
        """Test that all Steam profile options share the same dashboard group."""
        steam_keys = {
            "steam_profile_required_regular",
            "steam_profile_required_ally",
            "steam_profile_request_message",
            "screenshots_received_awaiting_steam_message",
            "steam_url_received_message",
            "invalid_steam_url_message",
            "auto_reject_steam_private",
            "reject_steam_private",
        }
        groups = {opt.group for opt in VERIFICATION_CONFIG_SCHEMA.options if opt.key in steam_keys}
        assert groups == {"Steam Profile"}

    def test_mod_embed_options_have_steam_status_placeholder(self) -> None:
        """Test that mod embed options include the steam_status placeholder."""
        for opt in VERIFICATION_CONFIG_SCHEMA.options:
            if opt.key in ("mod_embed_regular", "mod_embed_ally"):
                assert "steam_status" in (opt.placeholders or [])

    def test_mod_embed_options_have_steam_profile_url_placeholder(self) -> None:
        """Test that mod embed options include the steam_profile_url placeholder."""
        for opt in VERIFICATION_CONFIG_SCHEMA.options:
            if opt.key in ("mod_embed_regular", "mod_embed_ally"):
                assert "steam_profile_url" in (opt.placeholders or [])

    def test_mod_embed_options_have_steam_profile_link_placeholder(self) -> None:
        """Test that mod embed options include the steam_profile_link placeholder."""
        for opt in VERIFICATION_CONFIG_SCHEMA.options:
            if opt.key in ("mod_embed_regular", "mod_embed_ally"):
                assert "steam_profile_link" in (opt.placeholders or [])


class TestShardOptionsAreFoxholeOnly:
    """Anvil has no shard, so nothing about it is shown there."""

    @pytest.mark.parametrize(
        "key",
        [
            ConfigKey.VERIFICATION_SHARD,
            ConfigKey.AUTO_REJECT_WRONG_SHARD,
            ConfigKey.REJECT_WRONG_SHARD,
        ],
    )
    def test_hidden_on_anvil(self, key: ConfigKey) -> None:
        """Every shard option exists on Foxhole and disappears on Anvil."""
        keys_for = {
            game: {option.key for option in VERIFICATION_CONFIG_SCHEMA.options_for_game(game)}
            for game in (Game.FOXHOLE, Game.ANVIL)
        }

        assert key in keys_for[Game.FOXHOLE]
        assert key not in keys_for[Game.ANVIL]


class TestShardPlaceholdersAreFoxholeOnly:
    """Anvil templates do not list the shard placeholders."""

    SHARD_PLACEHOLDERS = {"shard", "expected_shard", "shard_status"}

    @staticmethod
    def _placeholders(game: Game) -> set[str]:
        """Every placeholder the schema lists for a game."""
        return {
            placeholder
            for option in VERIFICATION_CONFIG_SCHEMA.options_for_game(game)
            for placeholder in option.placeholders or []
        }

    def test_listed_on_foxhole(self) -> None:
        """Foxhole keeps every shard placeholder."""
        assert self.SHARD_PLACEHOLDERS <= self._placeholders(Game.FOXHOLE)

    def test_hidden_on_anvil(self) -> None:
        """Anvil lists none of them."""
        assert not self.SHARD_PLACEHOLDERS & self._placeholders(Game.ANVIL)


class TestScreenshotCountMessages:
    """Messages about the screenshots name the count instead of a fixed 2."""

    @pytest.mark.parametrize(
        "key",
        [
            ConfigKey.DM_INSTRUCTIONS_MESSAGE,
            ConfigKey.DM_INSTRUCTIONS_ALLY_MESSAGE,
            ConfigKey.WRONG_IMAGES_MESSAGE,
            ConfigKey.STEAM_URL_RECEIVED_MESSAGE,
        ],
    )
    def test_default_uses_the_placeholder(self, key: ConfigKey) -> None:
        """The placeholder is offered and the default relies on it."""
        option = VERIFICATION_CONFIG_SCHEMA.get_option(key)

        assert option is not None
        assert "screenshot_count" in (option.placeholders or [])
        assert "{screenshot_count}" in option.default
        assert "2 screenshots" not in option.default
