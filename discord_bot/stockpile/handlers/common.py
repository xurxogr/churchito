"""Checks and formatting shared by the stockpile command handlers."""

from datetime import datetime
from typing import Any

import discord

from discord_bot.common.utils import has_any_of_roles, utc_timestamp
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.formatters import format_message

NOT_ENABLED_TEXT = "This feature is not enabled."


async def authorize_command(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    roles_key: str | None,
) -> tuple[dict[str, Any], discord.Member] | None:
    """Run the checks every stockpile command starts with.

    The cog must be enabled, the command must run in the configured channel
    and, when ``roles_key`` is given, the member must hold one of the roles
    configured under it. Every failure is answered here.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        roles_key (str | None): Config key with the roles allowed to run the command

    Returns:
        tuple[dict[str, Any], discord.Member] | None: Configuration and member
            when the command may proceed, None otherwise
    """
    if not interaction.guild:
        return None

    if not await cog._is_cog_enabled(interaction.guild.id):
        await interaction.response.send_message(NOT_ENABLED_TEXT, ephemeral=True)
        return None

    config = await cog._get_config(interaction.guild.id)

    if not await cog._check_channel(interaction=interaction, config=config):
        return None

    member = interaction.user
    if not isinstance(member, discord.Member):
        return None

    if roles_key is not None:
        allowed_roles = config.get(roles_key) or []
        if not has_any_of_roles(member=member, role_ids=allowed_roles):
            await interaction.response.send_message(
                config.get(ConfigKey.NO_PERMISSION_TEXT) or "No permission.",
                ephemeral=True,
            )
            return None

    return config, member


async def answer_not_found(*, interaction: discord.Interaction, config: dict[str, Any]) -> None:
    """Answer with the configured "not found" text.

    Args:
        interaction (discord.Interaction): Discord interaction
        config (dict[str, Any]): Cog configuration
    """
    await interaction.response.send_message(
        config.get(ConfigKey.NOT_FOUND_TEXT) or "Not found.",
        ephemeral=True,
    )


def format_stored_stockpile_message(
    *,
    template: str,
    guild: discord.Guild,
    name: str,
    hex_display: str,
    city: str,
    code: str,
    view_role_ids: list[int],
    created_by: int,
    created_at: datetime,
) -> str:
    """Fill a success template with the data of an existing stockpile.

    Roles and creator are resolved from the guild; the ones that no longer
    exist are shown as ``Unknown(<id>)``.

    Args:
        template (str): Success message template
        guild (discord.Guild): Discord guild
        name (str): Stockpile name
        hex_display (str): Hex display name
        city (str): City name
        code (str): Access code
        view_role_ids (list[int]): Role IDs that can view the stockpile
        created_by (int): User ID who created the stockpile
        created_at (datetime): Creation timestamp

    Returns:
        str: Formatted message
    """
    role_names = [
        role.name if (role := guild.get_role(role_id)) else f"Unknown({role_id})"
        for role_id in view_role_ids
    ]
    roles_str = ", ".join(role_names) if role_names else "Everyone"
    roles_mention_str = (
        ", ".join(f"<@&{role_id}>" for role_id in view_role_ids) if view_role_ids else "Everyone"
    )

    creator_member = guild.get_member(created_by)
    creator_str = creator_member.display_name if creator_member else f"Unknown({created_by})"

    return format_message(
        template,
        name=name,
        hex=hex_display,
        city=city,
        code=code,
        roles=roles_str,
        roles_mention=roles_mention_str,
        creator=creator_str,
        creator_mention=f"<@{created_by}>",
        created_at=created_at.strftime("%Y-%m-%d %H:%M"),
        created_at_relative=f"<t:{utc_timestamp(created_at)}:R>",
    )
