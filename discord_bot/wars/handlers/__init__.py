"""Slash command handlers of the wars cog."""

from discord_bot.wars.handlers.end import handle_end
from discord_bot.wars.handlers.start import handle_start
from discord_bot.wars.handlers.status import handle_status

__all__ = ["handle_end", "handle_start", "handle_status"]
