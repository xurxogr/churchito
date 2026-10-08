"""Permission preamble shared by the panel management commands."""

from typing import Any

import discord

from discord_bot.common.utils import has_any_of_roles
from discord_bot.roles.enums import ConfigKey


async def require_manager(
    *, interaction: discord.Interaction, config: dict[str, Any]
) -> discord.Member | None:
    """Return the invoking member when they may manage panels.

    A member without one of the configured manage roles is answered with
    the no-permission text; a non-member (DM) is ignored silently.

    Args:
        interaction (discord.Interaction): Command interaction.
        config (dict[str, Any]): Cog configuration.

    Returns:
        discord.Member | None: The member, or None when the command must stop.
    """
    member = interaction.user
    if not isinstance(member, discord.Member):
        return None

    manage_roles = config.get(ConfigKey.MANAGE_ROLES) or []
    if not has_any_of_roles(member=member, role_ids=manage_roles):
        await interaction.response.send_message(
            config.get(ConfigKey.NO_PERMISSION_TEXT) or "No permission.",
            ephemeral=True,
        )
        return None

    return member
