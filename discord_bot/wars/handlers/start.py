"""Handler of the ``start`` subcommand: opens a new war for the guild."""

import logging
from datetime import UTC, datetime

import discord

from discord_bot.common.enums.event_type import EventType
from discord_bot.wars.cog_protocol import WarsCogHandlers
from discord_bot.wars.config import ConfigKey
from discord_bot.wars.events import war_event_payload
from discord_bot.wars.exceptions import WarAlreadyActiveError
from discord_bot.wars.formatters import build_war_context, format_message
from discord_bot.wars.handlers.common import authorize_command
from discord_bot.wars.notifications import send_war_notification
from discord_bot.wars.service import WarService

logger = logging.getLogger(__name__)


async def handle_start(
    *,
    cog: WarsCogHandlers,
    interaction: discord.Interaction,
    name: str,
    number: int | None,
    faction: str | None,
) -> None:
    """Start a war, announce it and publish ``WAR_STARTED``.

    The start runs under the guild lock so two simultaneous commands cannot
    both pass the "no active war" check.

    Args:
        cog (WarsCogHandlers): Wars cog.
        interaction (discord.Interaction): Discord interaction.
        name (str): War name.
        number (int | None): Official war number, if known.
        faction (str | None): Faction the guild fights for.
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.MANAGE_ROLES
    )
    if authorized is None:
        return
    config, member, guild = authorized
    now = datetime.now(UTC)

    async with cog._guild_locks.acquire(guild.id), cog.bot.database.session() as session:
        service = WarService(session)
        try:
            war = await service.start_war(
                guild_id=guild.id,
                name=name,
                started_by=member.id,
                number=number,
                faction=faction,
                started_at=now,
            )
        except WarAlreadyActiveError as e:
            active_context = build_war_context(war=e.war, guild=guild, now=now)
            await interaction.response.send_message(
                format_message(config.get(ConfigKey.ALREADY_ACTIVE_TEXT), **active_context),
                ephemeral=True,
            )
            return
        await session.commit()
        context = build_war_context(war=war, guild=guild, now=now)
        payload = war_event_payload(war)

    logger.info(f"[{guild.name}] War '{war.name}' started by {member.id}")
    await interaction.response.send_message(
        format_message(config.get(ConfigKey.START_SUCCESS_TEXT), **context),
        ephemeral=True,
    )
    await send_war_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.STARTED_NOTIFICATION,
        member=member,
        extra_data=context,
        label="started",
    )
    cog.bot.event_bus.emit(EventType.WAR_STARTED, payload)
