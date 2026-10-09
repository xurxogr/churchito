"""Configuration and schema for the verification cog."""

from discord_bot.common.enums.game import Game
from discord_bot.common.schemas.cog_config_schema import CogConfigSchema
from discord_bot.verification.config_schema import (
    ally,
    api,
    general,
    mod_messages,
    mod_panel,
    panel,
    regular,
    steam,
    user_messages,
)

COG_NAME = "verification"

# Deadline applied when SCREENSHOT_TIMEOUT_MINUTES is 0: without it, abandoned
# verifications would stay PENDING_SCREENSHOTS in the database forever
SCREENSHOT_FALLBACK_TIMEOUT_MINUTES = 1440

# Dashboard sections, in display order
VERIFICATION_CONFIG_SCHEMA = CogConfigSchema(
    cog_name=COG_NAME,
    display_name="Verification",
    description="User verification system with screenshots",
    icon="✅",
    games=frozenset({Game.FOXHOLE, Game.ANVIL}),
    options=[
        *general.OPTIONS,
        *panel.OPTIONS,
        *regular.OPTIONS,
        *ally.OPTIONS,
        *mod_panel.OPTIONS,
        *user_messages.OPTIONS,
        *mod_messages.OPTIONS,
        *api.OPTIONS,
        *steam.OPTIONS,
    ],
)
