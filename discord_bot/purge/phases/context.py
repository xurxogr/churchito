"""Shared state of a purge phase: bounded execution log, context and audit helpers."""

import logging
from collections import deque
from collections.abc import MutableSequence
from typing import Any, NamedTuple

import discord

from discord_bot.purge.cog_protocol import PurgeCogHandlers
from discord_bot.purge.enums import ConfigKey
from discord_bot.purge.formatters import format_message
from discord_bot.purge.models import PurgeRecord

logger = logging.getLogger(__name__)


# Bound the in-memory execution log: the mod message can only ever show the
# newest lines, so older ones are dropped as new ones arrive
EXECUTION_LOG_MAX_LINES = 50


def make_execution_log() -> deque[str]:
    """Create the bounded container for purge execution log lines.

    Returns:
        deque[str]: Deque keeping only the newest EXECUTION_LOG_MAX_LINES lines.
    """
    return deque(maxlen=EXECUTION_LOG_MAX_LINES)


class PhaseContext(NamedTuple):
    """Live objects shared by every step of a phase."""

    cog: PurgeCogHandlers
    guild: discord.Guild
    record: PurgeRecord
    config: dict[str, Any]
    audit_level: int
    execution_logs: MutableSequence[str]


def append_log(
    ctx: PhaseContext, min_level: int, key: ConfigKey, default: str, **values: str
) -> None:
    """Append a formatted audit line if the audit level allows it.

    Args:
        ctx (PhaseContext): Phase context.
        min_level (int): Minimum audit level required to log the line.
        key (ConfigKey): Config key holding the message template.
        default (str): Template used when the key is not configured.
        **values (str): Placeholder values for the template.
    """
    if ctx.audit_level < min_level:
        return
    ctx.execution_logs.append(format_message(ctx.config.get(key, default), **values))


async def update_progress(ctx: PhaseContext) -> None:
    """Refresh the moderation message with the current log (audit level >= 1).

    Args:
        ctx (PhaseContext): Phase context.
    """
    if ctx.audit_level < 1:
        return
    await ctx.cog._update_mod_message(
        guild=ctx.guild,
        record=ctx.record,
        config=ctx.config,
        execution_logs=ctx.execution_logs,
    )
