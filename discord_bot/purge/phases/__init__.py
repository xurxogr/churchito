"""Purge execution phases: cleaning, promotions and global role removal.

Each phase walks the guild members, applies role changes through a single
``member.edit`` call where possible, records per-user results through a
``UserResultSink`` and appends audit lines to the bounded execution log.
"""

from discord_bot.purge.phases.cleaning import (
    apply_cleaning_to_member,
    execute_cleaning_phase,
    execute_global_cleaning_phase,
)
from discord_bot.purge.phases.context import (
    EXECUTION_LOG_MAX_LINES,
    PhaseContext,
    make_execution_log,
)
from discord_bot.purge.phases.promotion import build_promotion_map, execute_promotion_phase
from discord_bot.purge.phases.removal import execute_global_removal_phase

__all__ = [
    "EXECUTION_LOG_MAX_LINES",
    "PhaseContext",
    "apply_cleaning_to_member",
    "build_promotion_map",
    "execute_cleaning_phase",
    "execute_global_cleaning_phase",
    "execute_global_removal_phase",
    "execute_promotion_phase",
    "make_execution_log",
]
