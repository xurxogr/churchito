"""Handler of the ``start`` subcommand: opens a new war for the guild."""

import logging
from datetime import UTC, datetime

import discord

from discord_bot.common.enums.event_type import EventType
from discord_bot.wars.cog_protocol import WarsCogHandlers
from discord_bot.wars.config import ConfigKey
from discord_bot.wars.events import war_event_payload
from discord_bot.wars.exceptions import (
    WarAlreadyActiveError,
    WarDateInFutureError,
    WarNumberNotHigherError,
)
from discord_bot.wars.formatters import build_war_context, format_message
from discord_bot.wars.handlers.common import (
    authorize_command,
    format_date,
    parse_date_argument,
    reply,
)
from discord_bot.wars.notifications import send_war_notification
from discord_bot.wars.service import WarService

logger = logging.getLogger(__name__)


async def handle_start(
    *,
    cog: WarsCogHandlers,
    interaction: discord.Interaction,
    number: int,
    faction: str,
    date: str | None,
) -> None:
    """Start a war, announce it and publish ``WAR_STARTED``.

    Repeating the number of the active war with a date only corrects its
    start: the user is told, nothing is announced and no event is emitted.
    The start runs under the guild lock so two simultaneous commands cannot
    both pass the "no active war" check.

    Args:
        cog (WarsCogHandlers): Wars cog.
        interaction (discord.Interaction): Discord interaction.
        number (int): Official war number.
        faction (str): Faction the guild plays in this war.
        date (str | None): Start date as typed by the user, or None for now.
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.MANAGE_ROLES
    )
    if authorized is None:
        return
    config, member, guild = authorized
    date_ok, started_at = await parse_date_argument(
        interaction=interaction, config=config, date=date
    )
    if not date_ok:
        return
    now = datetime.now(UTC)

    async with cog._guild_locks.acquire(guild.id), cog.bot.database.session() as session:
        service = WarService(session)
        try:
            war, created = await service.start_war(
                guild_id=guild.id,
                number=number,
                faction=faction,
                started_by=member.id,
                started_at=started_at,
            )
        except WarDateInFutureError as e:
            await reply(
                interaction,
                format_message(config.get(ConfigKey.DATE_IN_FUTURE_TEXT), date=format_date(e.date)),
            )
            return
        except WarAlreadyActiveError as e:
            active_context = build_war_context(war=e.war, guild=guild, now=now)
            await reply(
                interaction,
                format_message(config.get(ConfigKey.ALREADY_ACTIVE_TEXT), **active_context),
            )
            return
        except WarNumberNotHigherError as e:
            await reply(
                interaction,
                format_message(
                    config.get(ConfigKey.NUMBER_NOT_HIGHER_TEXT),
                    number=e.number,
                    last_number=e.last_number,
                ),
            )
            return
        await session.commit()
        context = build_war_context(war=war, guild=guild, now=now)
        payload = war_event_payload(war)

    if not created:
        logger.info(f"[{guild.name}] War '{war.name}' start corrected by {member.id}")
        await reply(
            interaction, format_message(config.get(ConfigKey.START_UPDATED_TEXT), **context)
        )
        return

    logger.info(f"[{guild.name}] War '{war.name}' started by {member.id}")
    await reply(interaction, format_message(config.get(ConfigKey.START_SUCCESS_TEXT), **context))
    await send_war_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.STARTED_NOTIFICATION,
        member=member,
        extra_data=context,
        label="started",
    )
    cog.bot.event_bus.emit(EventType.WAR_STARTED, payload)
