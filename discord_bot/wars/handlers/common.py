"""Checks shared by the wars command handlers."""

from typing import Any

import discord

from discord_bot.common.utils import has_any_of_roles
from discord_bot.wars.cog_protocol import WarsCogHandlers
from discord_bot.wars.config import ConfigKey

NOT_ENABLED_TEXT = "This feature is not enabled."
GUILD_ONLY_TEXT = "This command can only be used in a server."
FALLBACK_NO_PERMISSION_TEXT = "No permission."


async def authorize_command(
    *,
    cog: WarsCogHandlers,
    interaction: discord.Interaction,
    roles_key: str | None,
) -> tuple[dict[str, Any], discord.Member, discord.Guild] | None:
    """Run the checks every war command starts with.

    The command must run in a guild where the cog is enabled and, when
    ``roles_key`` is given, the member must hold one of the roles configured
    under it. Every failure is answered here with an ephemeral message.

    Args:
        cog (WarsCogHandlers): Wars cog.
        interaction (discord.Interaction): Discord interaction.
        roles_key (str | None): Config key with the roles allowed to run the command.

    Returns:
        tuple[dict[str, Any], discord.Member, discord.Guild] | None: Configuration,
            member and guild when the command may proceed, None otherwise.
    """
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        await interaction.response.send_message(GUILD_ONLY_TEXT, ephemeral=True)
        return None

    if not await cog._is_cog_enabled(guild.id):
        await interaction.response.send_message(NOT_ENABLED_TEXT, ephemeral=True)
        return None

    config = await cog._get_config(guild.id)

    if roles_key is not None:
        allowed_roles = config.get(roles_key) or []
        if not has_any_of_roles(member=member, role_ids=allowed_roles):
            await interaction.response.send_message(
                config.get(ConfigKey.NO_PERMISSION_TEXT) or FALLBACK_NO_PERMISSION_TEXT,
                ephemeral=True,
            )
            return None

    return config, member, guild
