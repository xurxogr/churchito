"""Stockpile command handlers.

- add: Create a stockpile (validation, guild-wide name uniqueness)
- show: List the stockpiles the member may view (grouped or compact)
- delete: Remove a stockpile by location and name
- edit: Change a stockpile's code, disambiguating by location when needed
- common: Shared authorization checks and success message formatting
"""

from discord_bot.stockpile.handlers.add import handle_stockpile_add
from discord_bot.stockpile.handlers.delete import handle_stockpile_delete
from discord_bot.stockpile.handlers.edit import handle_stockpile_edit
from discord_bot.stockpile.handlers.show import handle_stockpile_show

__all__ = [
    "handle_stockpile_add",
    "handle_stockpile_delete",
    "handle_stockpile_edit",
    "handle_stockpile_show",
]
