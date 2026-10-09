"""Guild-dependent checks on submitted config values (channels, roles, locks)."""

from typing import Any

from fastapi import Request

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.schemas.config_option import ConfigOption
from discord_bot.web.config_forms import convert_form_value


def validate_channel_permissions(request: Request, guild_id: int, channel_id: int) -> str | None:
    """Validate that the bot has permissions to send messages in a channel.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        channel_id (int): Channel ID

    Returns:
        str | None: Error message or None if has permissions
    """
    bot = request.app.state.bot
    if not bot:
        return None  # Cannot validate without bot

    guild = bot.get_guild(guild_id)
    if not guild:
        return None  # Cannot validate without guild

    channel = guild.get_channel(channel_id)
    if not channel:
        return f"Channel with ID {channel_id} not found"

    # Get bot permissions in the channel
    bot_member = guild.get_member(bot.user.id)
    if not bot_member:
        return None  # Cannot validate

    permissions = channel.permissions_for(bot_member)
    if not permissions.send_messages:
        return (
            f"The bot doesn't have permission to send messages in #{channel.name}. "
            f"Add the 'Send Messages' permission to the bot in that channel."
        )

    return None


def manageable_role_ids(option: ConfigOption, value: Any) -> list[int]:
    """Collect the role IDs in ``value`` that the bot must be able to manage.

    Args:
        option (ConfigOption): Option being saved
        value (Any): Converted value (int, list of ints or table rows)

    Returns:
        list[int]: Role IDs to check against the bot's hierarchy (empty when N/A)
    """
    if option.option_type == ConfigOptionType.TABLE:
        columns = [
            col["key"]
            for col in option.columns or []
            if col.get("type") == "role" and col.get("manageable_only")
        ]
        rows = value if isinstance(value, list) else []
        raw = [row.get(col) for row in rows if isinstance(row, dict) for col in columns]
    elif not option.manageable_only:
        return []
    elif option.option_type == ConfigOptionType.ROLE:
        raw = [value]
    elif option.option_type == ConfigOptionType.ROLE_LIST:
        raw = list(value) if isinstance(value, list) else []
    else:
        return []
    ids: list[int] = []
    for item in raw:
        if isinstance(item, int):
            ids.append(item)
        elif isinstance(item, str) and item.strip().isdigit():
            ids.append(int(item))  # Legacy string IDs in table rows
        # Anything else (blank, junk) is left to the regular type validation
    return ids


def validate_manageable_roles(
    request: Request, guild_id: int, option: ConfigOption, value: Any
) -> str | None:
    """Reject roles the bot cannot assign or remove (at or above its top role).

    Only applies to options (or table role columns) flagged ``manageable_only``;
    unknown role IDs are left to the regular validation.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        option (ConfigOption): Option being saved
        value (Any): Converted value

    Returns:
        str | None: Error message naming the offending roles, or None
    """
    bot = request.app.state.bot
    guild = bot.get_guild(guild_id) if bot else None
    if not guild:
        return None  # Cannot validate without the bot's view of the guild

    bot_top_role = guild.me.top_role
    roles = (guild.get_role(rid) for rid in manageable_role_ids(option=option, value=value))
    too_high = [f"@{role.name}" for role in roles if role is not None and role >= bot_top_role]
    if not too_high:
        return None
    return (
        f"'{option.name}': the bot cannot manage {', '.join(too_high)}. "
        f"Move the bot's role above them or pick roles below it."
    )


def prepare_option_value(
    request: Request,
    guild_id: int,
    option: ConfigOption,
    value: Any,
    locked_options: dict[str, Any],
) -> tuple[Any, str | None]:
    """Convert a submitted option value and run every check on it.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        option (ConfigOption): Option being saved, resolved for the guild's game
        value (Any): Raw submitted value
        locked_options (dict[str, Any]): Options locked by the deployment for this cog

    Returns:
        tuple[Any, str | None]: Converted value and the first error found, or None
    """
    # Locked options are hidden in the UI, but a crafted request must not
    # be able to write them either
    if option.key in locked_options:
        lock = locked_options[option.key]
        reason = lock.get("reason") if isinstance(lock, dict) else str(lock)
        return None, f"{option.key}: {reason or 'locked by the deployment configuration'}"

    try:
        converted_value = convert_form_value(value, option.option_type, option=option)
    except ValueError as e:
        return None, f"{option.key}: {e}"

    # The schema accepts every game's choices; a game-resolved option only its own
    if option.depends_on_game:
        is_valid, choice_error = option.validate_value(converted_value)
        if not is_valid:
            return None, f"{option.key}: {choice_error}"

    # Channel permissions / role hierarchy checks need the live guild
    guild_error = validate_option_value(
        request=request, guild_id=guild_id, option=option, value=converted_value
    )
    return converted_value, guild_error


def validate_option_value(
    request: Request, guild_id: int, option: ConfigOption, value: Any
) -> str | None:
    """Run the guild-dependent checks on a converted option value.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        option (ConfigOption): Option being saved
        value (Any): Converted value

    Returns:
        str | None: First error found, or None
    """
    if value and option.option_type == ConfigOptionType.CHANNEL:
        return validate_channel_permissions(request=request, guild_id=guild_id, channel_id=value)
    return validate_manageable_roles(request=request, guild_id=guild_id, option=option, value=value)
