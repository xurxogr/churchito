"""Handler of the stockpile add command."""

from datetime import UTC, datetime
from typing import Any

import discord

from discord_bot.common.utils import (
    get_hex_display_name,
    has_any_of_roles,
    is_valid_city,
    is_valid_hex,
)
from discord_bot.stockpile.cog_protocol import StockpileCogHandlers
from discord_bot.stockpile.enums import ConfigKey
from discord_bot.stockpile.formatters import format_message, validate_code
from discord_bot.stockpile.handlers.common import authorize_command
from discord_bot.stockpile.models import Stockpile
from discord_bot.stockpile.notifications import send_add_notification
from discord_bot.stockpile.service import StockpileService

MAX_NAME_LENGTH = 10


def _duplicate_message(*, name: str, existing: Stockpile, user_role_ids: list[int]) -> str:
    """Build the error shown when a stockpile name is already taken.

    Uniqueness is guild-wide, so the existing stockpile may sit at a location
    the user never typed. Its location is only revealed when the user is
    allowed to view it.

    Args:
        name (str): Requested stockpile name
        existing (Stockpile): Stockpile already holding that name
        user_role_ids (list[int]): Role IDs of the user running the command

    Returns:
        str: Error message
    """
    if not existing.can_view(user_role_ids):
        return f"A stockpile named **{name}** already exists."
    existing_hex_display = get_hex_display_name(existing.hex_key)
    return (
        f"A stockpile named **{name}** already exists at "
        f"**{existing_hex_display}** - **{existing.city}**."
    )


def _validation_error(
    *,
    config: dict[str, Any],
    hex: str,
    city: str,
    name: str,
    code: str,
) -> str | None:
    """Check the typed location, name and code.

    Args:
        config (dict[str, Any]): Cog configuration
        hex (str): Hex key
        city (str): City name
        name (str): Stockpile name
        code (str): Access code

    Returns:
        str | None: Error to answer with, or None when everything is valid
    """
    if not is_valid_hex(hex):
        return "Invalid hex location selected."
    if not is_valid_city(hex_key=hex, city=city):
        return "Invalid city selected for this hex."
    if len(name) > MAX_NAME_LENGTH:
        return f"Stockpile name must be {MAX_NAME_LENGTH} characters or less."
    if not validate_code(code):
        return config.get(ConfigKey.INVALID_CODE_TEXT) or "Invalid code."
    return None


def _resolve_view_roles(
    *,
    guild: discord.Guild,
    config: dict[str, Any],
    member: discord.Member,
    role_ids: list[str],
) -> list[discord.Role] | str:
    """Turn the chosen role IDs into roles the member may use.

    Args:
        guild (discord.Guild): Discord guild
        config (dict[str, Any]): Cog configuration
        member (discord.Member): Member creating the stockpile
        role_ids (list[str]): Role IDs as typed in the command

    Returns:
        list[discord.Role] | str: The roles, or the error to answer with
    """
    selected_roles: list[discord.Role] = []
    for role_id_str in role_ids:
        try:
            role = guild.get_role(int(role_id_str))
        except ValueError, TypeError:
            return "Invalid role selection."
        if role is None:
            return "One or more selected roles no longer exist."
        selected_roles.append(role)

    allowed_view_roles = config.get(ConfigKey.ALLOWED_VIEW_ROLES) or []
    if allowed_view_roles and any(role.id not in allowed_view_roles for role in selected_roles):
        return config.get(ConfigKey.INVALID_ROLES_TEXT) or "Invalid roles."

    # The creator must be able to see what they create: otherwise the
    # stockpile is invisible to them right after the success message
    if not has_any_of_roles(member=member, role_ids=[role.id for role in selected_roles]):
        return "You must have at least one of the selected view roles."

    return selected_roles


def _success_message(
    *,
    template: str,
    name: str,
    hex_display: str,
    city: str,
    code: str,
    roles: list[discord.Role],
    member: discord.Member,
    created_at: datetime,
) -> str:
    """Fill the add success template.

    Args:
        template (str): Success message template
        name (str): Stockpile name
        hex_display (str): Hex display name
        city (str): City name
        code (str): Access code
        roles (list[discord.Role]): View roles
        member (discord.Member): Creator
        created_at (datetime): Creation timestamp

    Returns:
        str: Formatted message
    """
    return format_message(
        template,
        name=name,
        hex=hex_display,
        city=city,
        code=code,
        roles=", ".join(r.name for r in roles) if roles else "Everyone",
        roles_mention=", ".join(r.mention for r in roles) if roles else "Everyone",
        creator=member.display_name,
        creator_mention=member.mention,
        created_at=created_at.strftime("%Y-%m-%d %H:%M"),
        created_at_relative=f"<t:{int(created_at.timestamp())}:R>",
    )


async def handle_stockpile_add(
    *,
    cog: StockpileCogHandlers,
    interaction: discord.Interaction,
    hex: str,
    city: str,
    name: str,
    code: str,
    role1: str,
    role2: str | None = None,
    role3: str | None = None,
) -> None:
    """Handle stockpile add command.

    Args:
        cog (StockpileCogHandlers): Stockpile cog
        interaction (discord.Interaction): Discord interaction
        hex (str): Hex key
        city (str): City name
        name (str): Stockpile name
        code (str): Access code
        role1 (str): First view role ID
        role2 (str | None): Second view role ID
        role3 (str | None): Third view role ID
    """
    authorized = await authorize_command(
        cog=cog, interaction=interaction, roles_key=ConfigKey.ADD_ROLES
    )
    if authorized is None or interaction.guild is None:
        return
    config, member = authorized
    guild = interaction.guild

    error = _validation_error(config=config, hex=hex, city=city, name=name, code=code)
    if error is not None:
        await interaction.response.send_message(error, ephemeral=True)
        return

    role_ids = [role_id for role_id in (role1, role2, role3) if role_id]
    resolved = _resolve_view_roles(guild=guild, config=config, member=member, role_ids=role_ids)
    if isinstance(resolved, str):
        await interaction.response.send_message(resolved, ephemeral=True)
        return
    selected_roles = resolved

    hex_display = get_hex_display_name(hex)
    user_role_ids = [role.id for role in member.roles]

    # Check for duplicate stockpile (guild-wide uniqueness). The table has
    # no unique constraint on the name, so check-and-create is serialized
    # per guild to keep two overlapping commands from both creating it
    async with (
        cog._creation_locks.acquire(guild.id),
        cog.bot.database.session() as session,
    ):
        service = StockpileService(session=session)
        existing = await service.get_by_guild_and_name(guild_id=guild.id, name=name)
        if existing:
            await interaction.response.send_message(
                _duplicate_message(name=name, existing=existing, user_role_ids=user_role_ids),
                ephemeral=True,
            )
            return

        await service.create(
            guild_id=guild.id,
            hex_key=hex,
            city=city,
            name=name,
            code=code,
            view_roles=[role.id for role in selected_roles],
            created_by=member.id,
            guild_name=guild.name,
        )
        await session.commit()
    cog._name_rows.invalidate(guild.id)

    now = datetime.now(UTC)
    success_template = config.get(ConfigKey.ADD_SUCCESS_TEXT)
    if success_template:
        success_msg = _success_message(
            template=success_template,
            name=name,
            hex_display=hex_display,
            city=city,
            code=code,
            roles=selected_roles,
            member=member,
            created_at=now,
        )
        await interaction.response.send_message(success_msg, ephemeral=True)
    else:
        # Acknowledge interaction without visible message
        await interaction.response.defer(ephemeral=True)

    await send_add_notification(
        guild=guild,
        config=config,
        name=name,
        hex_display=hex_display,
        city=city,
        code=code,
        roles=selected_roles,
        creator=member,
        created_at=now,
    )

    await cog._update_pinned_message(guild)
