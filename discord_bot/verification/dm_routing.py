"""Route incoming DMs to the pending verification of their author."""

import logging

import discord

from discord_bot.verification.cog_protocol import VerificationCogHandlers
from discord_bot.verification.enums import ConfigKey
from discord_bot.verification.handlers import handle_dm_screenshots
from discord_bot.verification.service import VerificationService

logger = logging.getLogger(__name__)

_DEFAULT_NO_PENDING_MESSAGE = (
    "You don't have any verification in progress. "
    "If you want to verify, use the verification panel in the server."
)


async def handle_dm(*, cog: VerificationCogHandlers, message: discord.Message) -> None:
    """Route a DM to the pending verification of its author, if any.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        message (discord.Message): Received DM.
    """
    verification_info = await cog._get_pending_verification(message.author.id)

    if verification_info is None:
        await respond_no_pending_verification(cog=cog, message=message)
        return

    guild_id, request_id = verification_info

    if not await cog._is_cog_enabled(guild_id):
        return

    await handle_dm_screenshots(cog=cog, message=message, guild_id=guild_id, request_id=request_id)


async def get_pending_verification(
    *, cog: VerificationCogHandlers, user_id: int
) -> tuple[int, int] | None:
    """Find the pending verification of a user, in memory first and then in the database.

    A database hit is restored into memory for later lookups.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        user_id (int): User ID.

    Returns:
        tuple[int, int] | None: (guild_id, request_id), or None without a pending request.
    """
    if user_id in cog._pending_dm_verifications:
        return cog._pending_dm_verifications[user_id]

    # Recently confirmed there is nothing pending: skip the database
    if cog._no_pending_dm_cache.get(user_id):
        return None

    async with cog.bot.database.session() as session:
        service = VerificationService(session=session)
        pending = await service.get_any_pending_by_user(user_id)

        if pending:
            cog._pending_dm_verifications[user_id] = (pending.guild_id, pending.id)
            return (pending.guild_id, pending.id)

    return None


async def respond_no_pending_verification(
    *, cog: VerificationCogHandlers, message: discord.Message
) -> None:
    """Tell a user without an active verification how to start one.

    Answered at most once per user per TTL of the no-pending cache: further
    DMs in that window are ignored without touching the database or Discord.

    Args:
        cog (VerificationCogHandlers): Verification cog.
        message (discord.Message): Received DM.
    """
    user_id = message.author.id
    if cog._no_pending_dm_cache.get(user_id):
        return
    cog._no_pending_dm_cache.set(key=user_id, value=True)

    # Use the configuration of the first shared guild with the cog enabled
    response = _DEFAULT_NO_PENDING_MESSAGE
    for guild in cog.bot.guilds:
        if not guild.get_member(user_id) or not await cog._is_cog_enabled(guild.id):
            continue
        config = await cog._get_all_config(guild.id)
        response = config.get(ConfigKey.NO_PENDING_VERIFICATION_MESSAGE) or response
        break

    try:
        await message.reply(response)
    except discord.Forbidden:
        pass  # Could not reply
