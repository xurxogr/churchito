"""Autocomplete choices for the stockpile commands.

Discord fires one request per keystroke, so the choices come from cached
data: the hex/city map is loaded once per process and the guild's stockpile
names are kept for a few seconds in the cog's ``_name_rows`` cache.
"""

import discord
from discord import app_commands

from discord_bot.common.utils import has_any_of_roles, load_hex_cities
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.service import (
    StockpileNameRow,
    StockpileService,
    distinct_names,
    names_at_location,
)

# Discord accepts at most this many choices per autocomplete answer
_MAX_CHOICES = 25


def _matching_choices(
    *, names: list[tuple[str, str]], current: str
) -> list[app_commands.Choice[str]]:
    """Keep the (name, value) pairs containing the typed text, up to Discord's limit.

    Args:
        names (list[tuple[str, str]]): Candidate (display name, value) pairs
        current (str): Current input value

    Returns:
        list[app_commands.Choice[str]]: Matching choices
    """
    current_lower = current.lower()
    choices = [
        app_commands.Choice(name=name, value=value)
        for name, value in names
        if current_lower in name.lower()
    ]
    return choices[:_MAX_CHOICES]


async def get_allowed_roles(
    *,
    cog: StockpileCogHandlers,
    guild: discord.Guild,
    exclude_role_ids: set[int] | None = None,
) -> list[discord.Role]:
    """Get allowed view roles for a guild, optionally excluding some.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild (discord.Guild): Discord guild
        exclude_role_ids (set[int] | None): Role IDs to exclude from the list

    Returns:
        list[discord.Role]: Filtered list of allowed roles
    """
    config = await cog._get_config(guild.id)
    allowed_role_ids = config.get(ConfigKey.ALLOWED_VIEW_ROLES) or []
    exclude = exclude_role_ids or set()
    roles = (guild.get_role(role_id) for role_id in allowed_role_ids if role_id not in exclude)
    return [role for role in roles if role]


def _selected_role_ids(*, interaction: discord.Interaction, params: tuple[str, ...]) -> set[int]:
    """Role IDs already chosen in other role parameters of the command.

    Args:
        interaction (discord.Interaction): Discord interaction
        params (tuple[str, ...]): Parameter names to read from the namespace

    Returns:
        set[int]: Role IDs to exclude from the next choice list
    """
    selected: set[int] = set()
    for param in params:
        role_id = getattr(interaction.namespace, param, None)
        if not role_id:
            continue
        try:
            selected.add(int(role_id))
        except ValueError, TypeError:
            continue
    return selected


async def role_autocomplete(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    current: str,
    exclude_params: tuple[str, ...] = (),
) -> list[app_commands.Choice[str]]:
    """Autocomplete for a view role, excluding the roles picked in other parameters.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        current (str): Current input value
        exclude_params (tuple[str, ...]): Role parameters already chosen (e.g. "role1")

    Returns:
        list[app_commands.Choice[str]]: Matching role choices
    """
    if not interaction.guild:
        return []

    exclude = _selected_role_ids(interaction=interaction, params=exclude_params)
    roles = await get_allowed_roles(cog=cog, guild=interaction.guild, exclude_role_ids=exclude)
    return _matching_choices(
        names=[(role.name, str(role.id)) for role in roles],
        current=current,
    )


async def hex_autocomplete(
    *,
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    """Autocomplete for hex selection.

    Args:
        interaction (discord.Interaction): Discord interaction
        current (str): Current input value

    Returns:
        list[app_commands.Choice[str]]: Matching hex choices
    """
    hex_data = load_hex_cities()
    return _matching_choices(
        names=[(data["display_name"], hex_key) for hex_key, data in hex_data.items()],
        current=current,
    )


async def city_autocomplete(
    *,
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    """Autocomplete for city selection, filtered by selected hex.

    Args:
        interaction (discord.Interaction): Discord interaction
        current (str): Current input value

    Returns:
        list[app_commands.Choice[str]]: Matching city choices
    """
    hex_key = interaction.namespace.hex
    if not hex_key:
        return []

    cities = load_hex_cities().get(hex_key, {}).get("major_locations", [])
    return _matching_choices(names=[(city, city) for city in cities], current=current)


async def stockpile_name_autocomplete(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    """Autocomplete for stockpile name (for delete command).

    Shows only stockpiles accessible to the user at the chosen hex and city.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        current (str): Current input value

    Returns:
        list[app_commands.Choice[str]]: Matching stockpile name choices
    """
    if not interaction.guild:
        return []

    hex_key = interaction.namespace.hex
    city = interaction.namespace.city
    if not hex_key or not city:
        return []

    member = interaction.user
    if not isinstance(member, discord.Member):
        return []

    user_role_ids = await _autocomplete_role_filter(
        cog=cog, member=member, manage_key=ConfigKey.DELETE_ROLES
    )
    rows = await get_name_rows(cog=cog, guild_id=interaction.guild.id)
    names = names_at_location(rows=rows, hex_key=hex_key, city=city, user_role_ids=user_role_ids)
    return _matching_choices(names=[(name, name) for name in names], current=current)


async def edit_stockpile_name_autocomplete(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    current: str,
) -> list[app_commands.Choice[str]]:
    """Autocomplete for stockpile name (for edit command).

    Unlike the delete autocomplete, this is not scoped to a hex/city
    since those are optional and only used to disambiguate.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        current (str): Current input value

    Returns:
        list[app_commands.Choice[str]]: Matching stockpile name choices
    """
    if not interaction.guild:
        return []

    member = interaction.user
    if not isinstance(member, discord.Member):
        return []

    user_role_ids = await _autocomplete_role_filter(
        cog=cog, member=member, manage_key=ConfigKey.EDIT_ROLES
    )
    rows = await get_name_rows(cog=cog, guild_id=interaction.guild.id)
    names = distinct_names(rows=rows, user_role_ids=user_role_ids)
    return _matching_choices(names=[(name, name) for name in names], current=current)


async def get_name_rows(*, cog: StockpileCogHandlers, guild_id: int) -> list[StockpileNameRow]:
    """Return the guild's stockpile name rows, loading them at most once per TTL.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        guild_id (int): Guild ID

    Returns:
        list[StockpileNameRow]: One row per stockpile in the guild
    """

    async def load() -> list[StockpileNameRow]:
        async with cog.bot.database.session() as session:
            return await StockpileService(session=session).get_name_rows(guild_id)

    return await cog._name_rows.get_or_load(guild_id, load)


async def _autocomplete_role_filter(
    *,
    cog: StockpileCogHandlers,
    member: discord.Member,
    manage_key: str,
) -> list[int] | None:
    """Decide which view-role filter a name autocomplete should apply.

    Members holding one of the configured manage roles (delete or edit)
    may act on any stockpile, so they get every name. Everyone else only
    sees the names they are allowed to view.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        member (discord.Member): Member typing the command
        manage_key (str): Config key holding the manage roles for the command

    Returns:
        list[int] | None: The member's role IDs, or None to bypass the filter
    """
    config = await cog._get_config(member.guild.id)
    manage_roles = config.get(manage_key) or []
    if has_any_of_roles(member=member, role_ids=manage_roles):
        return None
    return [role.id for role in member.roles]
