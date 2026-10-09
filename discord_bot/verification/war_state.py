"""Turn verification on and off from the war commands.

When a guild opts in through ``FOLLOW_WAR_STATE``, ``/war start`` enables its
verification and ``/war end`` disables it, as if the toggle had been flipped
from the dashboard: the flag is stored and the panel is rebuilt so its buttons
appear or disappear.
"""

import logging
from typing import Any

from discord_bot.common.services.config_service import ConfigService
from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.config import COG_NAME
from discord_bot.verification.enums import ConfigKey

logger = logging.getLogger(__name__)


async def follow_war_state(
    *, cog: VerificationCogHandlers, data: dict[str, Any], enabled: bool
) -> None:
    """Enable or disable verification of the guild a war event came from.

    Nothing happens when the guild is unknown, has the cog disabled, has not
    opted in, or already has verification in the wanted state.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        data (dict[str, Any]): Event payload from the wars cog (``guild_id``, ``name``…).
        enabled (bool): True after a war started, False after it ended.
    """
    guild_id = data.get("guild_id")
    guild = cog.bot.get_guild(guild_id) if guild_id else None
    if guild is None:
        return
    if not await cog._is_cog_enabled(guild.id):
        return

    config = await cog._get_all_config(guild.id)
    if not config.get(ConfigKey.FOLLOW_WAR_STATE):
        return
    currently_enabled = config.get(ConfigKey.VERIFICATION_ENABLED) is not False
    if currently_enabled == enabled:
        return

    state = "enabled" if enabled else "disabled"
    async with cog.bot.database.session() as session:
        config_service = ConfigService(session=session)
        saved, error = await config_service.set_value(
            guild_id=guild.id,
            cog_name=COG_NAME,
            key=ConfigKey.VERIFICATION_ENABLED,
            value=enabled,
        )
        if not saved:
            logger.warning(f"[{guild.name}] Could not {state[:-1]} verification: {error}")
            return
        await session.commit()

    cog._config_cache.invalidate(guild.id)
    logger.info(f"[{guild.name}] Verification {state} by war '{data.get('name')}'")
    await cog._check_verification_message(guild=guild, recreate=True)
