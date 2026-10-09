"""Checks shared by the wars command handlers."""

from datetime import datetime
from typing import Any

import discord

from discord_bot.common.utils import has_any_of_roles
from discord_bot.wars.cog_protocol import WarsCogHandlers
from discord_bot.wars.config import ConfigKey
from discord_bot.wars.dates import parse_war_date
from discord_bot.wars.formatters import format_message

NOT_ENABLED_TEXT = "This feature is not enabled."
GUILD_ONLY_TEXT = "This command can only be used in a server."
FALLBACK_NO_PERMISSION_TEXT = "No permission."
DATE_DISPLAY_FORMAT = "%Y-%m-%d %H:%M"


async def reply(interaction: discord.Interaction, text: str) -> None:
    """Answer the command with an ephemeral message.

    Args:
        interaction (discord.Interaction): Discord interaction.
        text (str): Message to send.
    """
    await interaction.response.send_message(text, ephemeral=True)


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
        await reply(interaction, GUILD_ONLY_TEXT)
        return None

    if not await cog._is_cog_enabled(guild.id):
        await reply(interaction, NOT_ENABLED_TEXT)
        return None

    config = await cog._get_config(guild.id)

    if roles_key is not None:
        allowed_roles = config.get(roles_key) or []
        if not has_any_of_roles(member=member, role_ids=allowed_roles):
            await reply(
                interaction, config.get(ConfigKey.NO_PERMISSION_TEXT) or FALLBACK_NO_PERMISSION_TEXT
            )
            return None

    return config, member, guild


async def parse_date_argument(
    *,
    interaction: discord.Interaction,
    config: dict[str, Any],
    date: str | None,
) -> tuple[bool, datetime | None]:
    """Read the optional date argument, answering the user when it is malformed.

    Args:
        interaction (discord.Interaction): Discord interaction.
        config (dict[str, Any]): Guild configuration with the error texts.
        date (str | None): Date as typed by the user, or None when omitted.

    Returns:
        tuple[bool, datetime | None]: ``(True, instant)`` when the argument is usable
            (the instant is None when omitted), ``(False, None)`` after rejecting it.
    """
    if date is None:
        return True, None
    try:
        return True, parse_war_date(date)
    except ValueError:
        await reply(interaction, format_message(config.get(ConfigKey.INVALID_DATE_TEXT), date=date))
        return False, None


def format_date(value: datetime) -> str:
    """Render an instant the way the messages show dates.

    Args:
        value (datetime): Instant to render.

    Returns:
        str: ``YYYY-MM-DD HH:MM``.
    """
    return value.strftime(DATE_DISPLAY_FORMAT)
