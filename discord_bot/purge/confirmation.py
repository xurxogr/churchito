"""User confirmation button: members toggle their "I stay" confirmation."""

import logging
from typing import Any

import discord

from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey, PurgeStatus
from discord_bot.purge.service import PurgeService

logger = logging.getLogger(__name__)


async def handle_confirm(
    *, cog: PurgeCogHandlers, interaction: discord.Interaction, public_id: str
) -> None:
    """Handle a stay confirmation (toggle).

    Args:
        cog (PurgeCogHandlers): Purge cog.
        interaction (discord.Interaction): Button interaction.
        public_id (str): Public ID of the purge record (NanoID).
    """
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return

    guild = interaction.guild
    user = interaction.user

    config = await cog._get_config(guild.id)

    # Serialized per record, see the moderation module
    async with cog._vote_locks.acquire(public_id), cog.bot.database.session() as session:
        purge_service = PurgeService(session)

        record = await purge_service.get_by_public_id(public_id)
        if not record or record.guild_id != guild.id:
            await interaction.response.send_message("Purge not found.", ephemeral=True)
            return

        if record.status != PurgeStatus.AUTHORIZED:
            await interaction.response.send_message(
                "This purge is no longer active.", ephemeral=True
            )
            return

        if user.id in record.confirmed_by:
            await purge_service.remove_confirmation(purge_id=record.id, user_id=user.id)
            message = config.get(
                ConfigKey.USER_REMOVED_REACTION_TEXT, "You have withdrawn your confirmation."
            )
            await _set_reaction_role(guild=guild, user=user, config=config, confirmed=False)
        else:
            await purge_service.add_confirmation(purge_id=record.id, user_id=user.id)
            message = config.get(
                ConfigKey.USER_FIRST_REACTION_TEXT, "You have confirmed your stay."
            )
            await _set_reaction_role(guild=guild, user=user, config=config, confirmed=True)

        await session.commit()

        await interaction.response.send_message(message, ephemeral=True)


async def _set_reaction_role(
    *, guild: discord.Guild, user: discord.Member, config: dict[str, Any], confirmed: bool
) -> None:
    """Give or take the configured reaction role, best effort.

    The confirmation is what spares the user from the purge, so a failing
    role update must not roll it back and kill the interaction.

    Args:
        guild (discord.Guild): Discord guild.
        user (discord.Member): Member who clicked.
        config (dict[str, Any]): Cog configuration.
        confirmed (bool): True to assign the role, False to remove it.
    """
    reaction_role_id = config.get(ConfigKey.USER_REACTION_ROLE)
    if not reaction_role_id:
        return
    role = guild.get_role(reaction_role_id)
    if not role:
        return

    try:
        if confirmed:
            await user.add_roles(role)
        else:
            await user.remove_roles(role)
    except discord.HTTPException as e:
        action = "assign" if confirmed else "remove"
        preposition = "to" if confirmed else "from"
        logger.warning(
            f"[{guild.name}] Could not {action} role @{role.name} {preposition} {user.name}: {e}"
        )
