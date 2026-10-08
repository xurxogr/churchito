"""Reactions to dashboard configuration changes and cog toggles."""

import logging

import discord

from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import delete_message
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey

logger = logging.getLogger(__name__)

# Configuration keys that require updating the panel
PANEL_UPDATE_KEYS = frozenset(
    {
        ConfigKey.VERIFICATION_ENABLED,
        ConfigKey.VERIFICATION_CHANNEL,
        ConfigKey.MOD_NOTIFICATION_CHANNEL,
        ConfigKey.VERIFY_BUTTON_TEXT,
        ConfigKey.VERIFY_ALLY_BUTTON_TEXT,
        ConfigKey.VERIFICATION_PANEL_MESSAGE,
        ConfigKey.VERIFICATION_DISABLED_MESSAGE,
    }
)

# Configuration keys that require updating moderation embeds
MOD_EMBED_UPDATE_KEYS = frozenset(
    {
        ConfigKey.MOD_EMBED_REGULAR,
        ConfigKey.MOD_EMBED_ALLY,
        ConfigKey.STATUS_AWAITING_SCREENSHOTS,
        ConfigKey.STATUS_PENDING_REVIEW,
        ConfigKey.ACCEPT_BUTTON_TEXT,
        ConfigKey.REJECT_BUTTON_TEXT,
        ConfigKey.PLAYER_INFO_SECTIONS,
        ConfigKey.HISTORY_LABEL,
        ConfigKey.STEAM_PROFILE_REQUIRED_REGULAR,
        ConfigKey.STEAM_PROFILE_REQUIRED_ALLY,
    }
)


async def handle_config_changed(
    *, cog: VerificationCogHandlers, guild: discord.Guild, keys: list[str]
) -> None:
    """Refresh the panel and the moderation embeds affected by a config change.

    The panel and the embeds are each updated once, however many keys changed.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild (discord.Guild): Guild where the configuration changed.
        keys (list[str]): Configuration keys that changed.
    """
    cog._config_cache.invalidate(guild.id)
    cog._schedule.reset(guild.id)
    keys_set = set(keys)

    changed_panel_keys = keys_set & PANEL_UPDATE_KEYS
    if changed_panel_keys:
        logger.info(f"[{guild.name}] Config changed {changed_panel_keys}, updating panel")
        await cog._check_verification_message(guild=guild, recreate=True)

    changed_embed_keys = keys_set & MOD_EMBED_UPDATE_KEYS
    if changed_embed_keys:
        logger.info(f"[{guild.name}] Config changed {changed_embed_keys}, updating embeds")
        await cog._rebuild_pending_embeds_for_guild(guild)


async def handle_cog_toggled(
    *, cog: VerificationCogHandlers, guild: discord.Guild, enabled: bool
) -> None:
    """Create the panel when the cog is enabled, remove it when disabled.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild (discord.Guild): Guild where the state changed.
        enabled (bool): True if enabled, False if disabled.
    """
    cog._config_cache.invalidate(guild.id)
    cog._schedule.reset(guild.id)
    if enabled:
        logger.info(f"[{guild.name}] Cog enabled, creating panel")
        await cog._check_verification_message(guild=guild, recreate=True)
        return

    logger.info(f"[{guild.name}] Cog disabled, removing panel")
    await _remove_panel(cog=cog, guild=guild)
    cog._config_cache.invalidate(guild.id)


async def _remove_panel(*, cog: VerificationCogHandlers, guild: discord.Guild) -> None:
    """Delete the posted panel message and clear its stored IDs.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        guild (discord.Guild): Guild whose panel to remove.
    """
    async with cog.bot.database.session() as session:
        config_service = ConfigService(session=session)
        config = await config_service.get_all_config(guild_id=guild.id, cog_name=COG_NAME)

        panel_message_id = config.get(ConfigKey.PANEL_MESSAGE_ID)
        panel_channel_id = config.get(ConfigKey.PANEL_CHANNEL_ID)
        if not panel_message_id or not panel_channel_id:
            return

        await delete_message(
            guild=guild,
            channel_id=panel_channel_id,
            message_id=panel_message_id,
        )

        for key in (ConfigKey.PANEL_MESSAGE_ID, ConfigKey.PANEL_CHANNEL_ID):
            await config_service.set_value(
                guild_id=guild.id, cog_name=COG_NAME, key=key, value=None
            )
        await session.commit()
