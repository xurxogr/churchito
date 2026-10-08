"""Reaction hot path: turn a reaction on a posted panel into a role change.

``handle_reaction`` runs for every reaction in every guild, so it answers
from caches before touching the database and serializes per user so two
quick reactions from the same member are applied in order.
"""

import logging
from typing import Any

import discord

from discord_bot.roles.cog_protocol import RolesCogHandlers
from discord_bot.roles.emoji import find_mapping_emoji
from discord_bot.roles.models import PanelType, ReactionPanel
from discord_bot.roles.notifications import on_role_added, on_role_removed, send_missing_role_dm
from discord_bot.roles.service import ReactionRolesService

logger = logging.getLogger(__name__)


async def handle_reaction(
    *, cog: RolesCogHandlers, payload: discord.RawReactionActionEvent, is_add: bool
) -> None:
    """Process a reaction event on a posted panel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        payload (discord.RawReactionActionEvent): Raw reaction event payload.
        is_add (bool): True if the reaction was added, False if removed.
    """
    if not payload.guild_id:
        return

    guild = cog.bot.get_guild(payload.guild_id)
    if not guild:
        return

    # Cached: this runs for every reaction in the guild
    if not await cog._is_cog_enabled(guild.id):
        return

    # Skip messages that are not posted panels without touching the database
    panel_messages = await get_panel_messages_cached(cog=cog, guild_id=guild.id)
    if (payload.channel_id, payload.message_id) not in panel_messages:
        return

    async with cog._user_locks.acquire(payload.user_id):
        await process_reaction(cog=cog, payload=payload, guild=guild, is_add=is_add)


async def get_panel_messages_cached(
    *, cog: RolesCogHandlers, guild_id: int
) -> frozenset[tuple[int, int]]:
    """Get the (channel_id, message_id) pairs of posted panels, cached per guild.

    Args:
        cog (RolesCogHandlers): Roles cog.
        guild_id (int): Guild ID.

    Returns:
        frozenset[tuple[int, int]]: Locations of posted panel messages.
    """
    return await cog._panel_messages_cache.get_or_load(
        key=guild_id, loader=lambda: load_panel_messages(cog=cog, guild_id=guild_id)
    )


async def load_panel_messages(
    *, cog: RolesCogHandlers, guild_id: int
) -> frozenset[tuple[int, int]]:
    """Load the locations of all posted panels for a guild from the database.

    Args:
        cog (RolesCogHandlers): Roles cog.
        guild_id (int): Guild ID.

    Returns:
        frozenset[tuple[int, int]]: (channel_id, message_id) of posted panels.
    """
    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)
        panels = await service.get_all_for_guild(guild_id)
    return frozenset((panel.channel_id, panel.message_id) for panel in panels if panel.message_id)


async def _resolve_member(
    *, guild: discord.Guild, payload: discord.RawReactionActionEvent
) -> discord.Member | None:
    """Get the member who reacted, fetching them only when necessary.

    Args:
        guild (discord.Guild): Discord guild.
        payload (discord.RawReactionActionEvent): Raw reaction event payload.

    Returns:
        discord.Member | None: The member, or None when they left the guild.
    """
    # Reaction adds carry the member in the payload, so an uncached member
    # only costs an API fetch on removals
    member = guild.get_member(payload.user_id) or payload.member
    if member:
        return member
    try:
        return await guild.fetch_member(payload.user_id)
    except discord.NotFound:
        return None


async def process_reaction(
    *,
    cog: RolesCogHandlers,
    payload: discord.RawReactionActionEvent,
    guild: discord.Guild,
    is_add: bool,
) -> None:
    """Apply a reaction on a posted panel, under the user lock.

    Args:
        cog (RolesCogHandlers): Roles cog.
        payload (discord.RawReactionActionEvent): Raw reaction event payload.
        guild (discord.Guild): Discord guild.
        is_add (bool): True if the reaction was added, False if removed.
    """
    # Lookup panel by message; the session closes before any Discord
    # call so a slow API round-trip never holds a database connection
    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)
        panel = await service.get_by_message_id(
            guild_id=guild.id,
            channel_id=payload.channel_id,
            message_id=payload.message_id,
        )

    if not panel:
        return

    member = await _resolve_member(guild=guild, payload=payload)
    if not member:
        return

    member_role_ids = [r.id for r in member.roles]
    if not panel.has_required_role(member_role_ids):
        if is_add:
            await remove_user_reaction(
                guild=guild,
                channel_id=payload.channel_id,
                message_id=payload.message_id,
                emoji=payload.emoji,
                user_id=payload.user_id,
            )
            if panel.dm_on_missing_role:
                await send_missing_role_dm(cog=cog, panel=panel, guild=guild, member=member)
        return

    emoji_str = str(payload.emoji.name)
    emoji_id = payload.emoji.id if payload.emoji.is_custom_emoji() else None
    mapping = panel.find_mapping_by_emoji(emoji_str, emoji_id)
    if not mapping:
        # Invalid reaction - remove it
        if is_add:
            await remove_user_reaction(
                guild=guild,
                channel_id=payload.channel_id,
                message_id=payload.message_id,
                emoji=payload.emoji,
                user_id=payload.user_id,
            )
        return

    role_id_raw = mapping.get("role_id")
    if not role_id_raw:
        logger.warning(f"[{guild.name}] No role_id in mapping for panel {panel.name}")
        return

    # Ensure role_id is an integer (may come as string from JSON)
    role_id = int(role_id_raw)
    role = guild.get_role(role_id)
    if not role:
        logger.warning(f"[{guild.name}] Role {role_id} not found for panel {panel.name}")
        return

    config = await cog._get_config(guild.id)

    if panel.panel_type == PanelType.TOGGLE:
        await handle_toggle(
            panel=panel, guild=guild, member=member, role=role, is_add=is_add, config=config
        )
    elif panel.panel_type == PanelType.EXCLUSIVE:
        await handle_exclusive(
            panel=panel,
            guild=guild,
            member=member,
            role=role,
            is_add=is_add,
            config=config,
            channel_id=payload.channel_id,
            message_id=payload.message_id,
        )
    elif panel.panel_type == PanelType.VERIFY:
        await handle_verify(
            panel=panel,
            guild=guild,
            member=member,
            role=role,
            is_add=is_add,
            config=config,
            channel_id=payload.channel_id,
            message_id=payload.message_id,
            emoji=payload.emoji,
            user_id=payload.user_id,
        )


async def handle_toggle(
    *,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
    role: discord.Role,
    is_add: bool,
    config: dict[str, Any],
) -> None:
    """Handle a toggle panel: add the role on react, remove it on unreact.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member who reacted.
        role (discord.Role): Role to add or remove.
        is_add (bool): True if the reaction was added.
        config (dict[str, Any]): Cog configuration.
    """
    try:
        if is_add:
            if role not in member.roles:
                await member.add_roles(role, reason=f"Reaction role panel: {panel.name}")
                await on_role_added(
                    panel=panel, guild=guild, member=member, role=role, config=config
                )
        elif role in member.roles:
            await member.remove_roles(role, reason=f"Reaction role panel: {panel.name}")
            await on_role_removed(panel=panel, guild=guild, member=member, role=role, config=config)
    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Cannot modify role {role.name} - insufficient permissions")
    except Exception as e:
        logger.error(f"[{guild.name}] Error handling toggle: {e}")


async def handle_exclusive(
    *,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
    role: discord.Role,
    is_add: bool,
    config: dict[str, Any],
    channel_id: int,
    message_id: int,
) -> None:
    """Handle an exclusive panel: a member holds at most one of its roles.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member who reacted.
        role (discord.Role): Role to add.
        is_add (bool): True if the reaction was added.
        config (dict[str, Any]): Cog configuration.
        channel_id (int): Channel ID.
        message_id (int): Message ID.
    """
    panel_roles = set(panel.get_all_role_ids())
    member_role_ids = {r.id for r in member.roles}

    if not is_add:
        # On unreact: only remove if the member keeps another role of this panel
        other_roles = panel_roles & member_role_ids - {role.id}
        if not other_roles:
            return

        try:
            await member.remove_roles(role, reason=f"Reaction role panel: {panel.name}")
            await on_role_removed(panel=panel, guild=guild, member=member, role=role, config=config)
        except discord.Forbidden:
            logger.warning(f"[{guild.name}] Cannot remove role {role.name}")
        except discord.HTTPException as e:
            # Tolerated like in the react branch: an escaping error (e.g.
            # the role was deleted between the lookup and this call) would
            # bubble out of the reaction event instead
            logger.warning(f"[{guild.name}] Could not remove role {role.name}: {e}")
        return

    # The member must already hold a panel role to switch (exclusive_require_existing)
    if panel.exclusive_require_existing and not panel_roles & member_role_ids:
        emoji = find_mapping_emoji(panel_mappings=panel.role_mappings, role_id=role.id)
        if emoji:
            await remove_user_reaction(
                guild=guild,
                channel_id=channel_id,
                message_id=message_id,
                emoji=emoji,
                user_id=member.id,
            )
        return

    try:
        # On react: drop the other panel roles and their reactions first
        roles_to_remove = [r for r in member.roles if r.id in panel_roles and r.id != role.id]
        if roles_to_remove:
            await member.remove_roles(
                *roles_to_remove, reason=f"Reaction role panel: {panel.name} (exclusive mode)"
            )
            for removed in roles_to_remove:
                emoji = find_mapping_emoji(panel_mappings=panel.role_mappings, role_id=removed.id)
                if emoji:
                    await remove_user_reaction(
                        guild=guild,
                        channel_id=channel_id,
                        message_id=message_id,
                        emoji=emoji,
                        user_id=member.id,
                    )

        if role not in member.roles:
            await member.add_roles(role, reason=f"Reaction role panel: {panel.name}")
            await on_role_added(panel=panel, guild=guild, member=member, role=role, config=config)

    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Cannot modify roles for exclusive panel")
    except Exception as e:
        logger.error(f"[{guild.name}] Error handling exclusive: {e}")


async def handle_verify(
    *,
    panel: ReactionPanel,
    guild: discord.Guild,
    member: discord.Member,
    role: discord.Role,
    is_add: bool,
    config: dict[str, Any],
    channel_id: int,
    message_id: int,
    emoji: discord.PartialEmoji,
    user_id: int,
) -> None:
    """Handle a verify panel: one-time selection, the reaction is removed afterwards.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.
        member (discord.Member): Member who reacted.
        role (discord.Role): Role to add.
        is_add (bool): True if the reaction was added.
        config (dict[str, Any]): Cog configuration.
        channel_id (int): Channel ID.
        message_id (int): Message ID.
        emoji (discord.PartialEmoji): Emoji used.
        user_id (int): User ID.
    """
    if not is_add:
        # The bot removes the reaction itself, so ignore the removal event
        return

    try:
        if role not in member.roles:
            await member.add_roles(role, reason=f"Reaction role panel: {panel.name} (verify)")
            await on_role_added(panel=panel, guild=guild, member=member, role=role, config=config)

        await remove_user_reaction(
            guild=guild,
            channel_id=channel_id,
            message_id=message_id,
            emoji=emoji,
            user_id=user_id,
        )

    except discord.Forbidden:
        logger.warning(f"[{guild.name}] Cannot add role {role.name} for verify panel")
    except Exception as e:
        logger.error(f"[{guild.name}] Error handling verify: {e}")


async def remove_user_reaction(
    *,
    guild: discord.Guild,
    channel_id: int,
    message_id: int,
    emoji: discord.PartialEmoji,
    user_id: int,
) -> None:
    """Remove a user's reaction from a message.

    Args:
        guild (discord.Guild): Discord guild.
        channel_id (int): Channel ID.
        message_id (int): Message ID.
        emoji (discord.PartialEmoji): Emoji to remove.
        user_id (int): User whose reaction to remove.
    """
    try:
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        # One request instead of fetch + remove, and a Snowflake is enough
        # for the removal, so an uncached member no longer skips it
        partial_message = channel.get_partial_message(message_id)
        await partial_message.remove_reaction(emoji, discord.Object(id=user_id))
    except discord.Forbidden:
        logger.debug(f"[{guild.name}] Cannot remove reaction - no permission")
    except discord.NotFound:
        pass
    except Exception as e:
        logger.error(f"[{guild.name}] Error removing reaction: {e}")
