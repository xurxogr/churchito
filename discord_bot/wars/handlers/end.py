"""Handler of the ``end`` subcommand: closes the active war of the guild."""

import logging
from datetime import UTC, datetime

import discord

from discord_bot.common.enums.event_type import EventType
from discord_bot.wars.cog_protocol import WarsCogHandlers
from discord_bot.wars.config import ConfigKey
from discord_bot.wars.events import war_event_payload
from discord_bot.wars.exceptions import (
    NoActiveWarError,
    WarDateInFutureError,
    WarEndBeforeStartError,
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


async def handle_end(
    *,
    cog: WarsCogHandlers,
    interaction: discord.Interaction,
    winner_faction: str,
    date: str | None,
) -> None:
    """End the active war, announce it and publish ``WAR_ENDED``.

    Args:
        cog (WarsCogHandlers): Wars cog.
        interaction (discord.Interaction): Discord interaction.
        winner_faction (str): Faction that won.
        date (str | None): End date as typed by the user, or None for now.
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.MANAGE_ROLES
    )
    if authorized is None:
        return
    config, member, guild = authorized
    date_ok, ended_at = await parse_date_argument(interaction=interaction, config=config, date=date)
    if not date_ok:
        return
    now = datetime.now(UTC)

    async with cog._guild_locks.acquire(guild.id), cog.bot.database.session() as session:
        service = WarService(session)
        try:
            war = await service.end_war(
                guild_id=guild.id,
                ended_by=member.id,
                winner_faction=winner_faction,
                ended_at=ended_at,
            )
        except WarDateInFutureError as e:
            await reply(
                interaction,
                format_message(config.get(ConfigKey.DATE_IN_FUTURE_TEXT), date=format_date(e.date)),
            )
            return
        except NoActiveWarError:
            await reply(
                interaction, config.get(ConfigKey.NO_ACTIVE_WAR_TEXT) or "There is no active war."
            )
            return
        except WarEndBeforeStartError as e:
            active_context = build_war_context(war=e.war, guild=guild, now=now)
            await reply(
                interaction,
                format_message(config.get(ConfigKey.END_BEFORE_START_TEXT), **active_context),
            )
            return
        await session.commit()
        context = build_war_context(war=war, guild=guild, now=now)
        payload = war_event_payload(war)

    logger.info(f"[{guild.name}] War '{war.name}' ended by {member.id}")
    await reply(interaction, format_message(config.get(ConfigKey.END_SUCCESS_TEXT), **context))
    await send_war_notification(
        guild=guild,
        config=config,
        template_key=ConfigKey.ENDED_NOTIFICATION,
        member=member,
        extra_data=context,
        label="ended",
    )
    cog.bot.event_bus.emit(EventType.WAR_ENDED, payload)
