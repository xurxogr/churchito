"""Tell the verification API to re-check the current war when one starts or ends.

The wars cog emits ``WAR_STARTED`` / ``WAR_ENDED`` on the bot event bus. The
verification API caches the war it reads screenshots against, so every one of
those events triggers one ``POST`` to its sync endpoint, whichever guild it came
from, and the API decides on its own which war is live.
"""

import logging
from typing import Any

from discord_bot.verification.api_client import sync_war
from discord_bot.verification.cog_protocol import VerificationCogHandlers

logger = logging.getLogger(__name__)


async def on_war_changed(*, cog: VerificationCogHandlers, data: dict[str, Any]) -> None:
    """Handle a war started/ended event by syncing the verification API.

    Args:
        cog (VerificationCogHandlers): Cog whose bot settings hold the API details.
        data (dict[str, Any]): Event payload from the wars cog (``guild_id``, ``name``…).
    """
    settings = cog.bot.settings.verification
    url = settings.resolved_sync_url()
    label = f"war sync guild {data.get('guild_id')}"
    if not url:
        logger.debug(f"[{label}] No sync URL configured, skipping")
        return

    result = await sync_war(
        url=url,
        api_key=settings.api_key,
        timeout_seconds=settings.api_timeout,
        label=label,
    )
    if result.success:
        logger.info(
            f"[{label}] Verification API synced: war {result.war_number}, day {result.war_day}"
        )
    else:
        logger.warning(
            f"[{label}] Verification API sync failed "
            f"(status {result.status_code}): {result.error_message}"
        )
