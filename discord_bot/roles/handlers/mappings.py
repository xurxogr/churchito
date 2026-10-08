"""Emoji-role mapping commands: add_role and remove_role."""

import discord

from discord_bot.common.utils import find_unassignable_roles
from discord_bot.roles.access import require_manager
from discord_bot.roles.cog_protocol import RolesCogHandlers
from discord_bot.roles.emoji import parse_emoji
from discord_bot.roles.enums import ConfigKey
from discord_bot.roles.formatters import format_emoji_display
from discord_bot.roles.models import MAX_ROLE_MAPPINGS
from discord_bot.roles.notifications import send_panel_edited_audit
from discord_bot.roles.service import ReactionRolesService


async def handle_add_role(
    *,
    cog: RolesCogHandlers,
    interaction: discord.Interaction,
    panel_name: str,
    emoji: str,
    role: discord.Role,
    display_name: str | None,
) -> None:
    """Add an emoji-role mapping to a panel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        panel_name (str): Panel name.
        emoji (str): Emoji string.
        role (discord.Role): Role to assign when reacted.
        display_name (str | None): Optional display name for the option.
    """
    if not interaction.guild:
        return

    config = await cog._get_config(interaction.guild.id)
    member = await require_manager(interaction=interaction, config=config)
    if member is None:
        return

    problems = find_unassignable_roles(guild=interaction.guild, roles=[role], actor=member)
    if problems:
        await interaction.response.send_message(
            "Cannot map this role: " + "; ".join(problems),
            ephemeral=True,
        )
        return

    emoji_str, emoji_id = parse_emoji(emoji)

    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)

        panel = await service.get_by_name(guild_id=interaction.guild.id, name=panel_name)
        if not panel:
            await interaction.response.send_message(
                config.get(ConfigKey.NOT_FOUND_TEXT) or "Panel not found.",
                ephemeral=True,
            )
            return

        if panel.find_mapping_by_emoji(emoji_str, emoji_id):
            await interaction.response.send_message(
                f"Emoji {emoji} is already mapped to a role in this panel.",
                ephemeral=True,
            )
            return

        # A message holds at most MAX_ROLE_MAPPINGS distinct reactions,
        # so any mapping beyond that could never be selected (the
        # dashboard enforces the same limit)
        if len(panel.role_mappings) >= MAX_ROLE_MAPPINGS:
            await interaction.response.send_message(
                f"This panel already has {MAX_ROLE_MAPPINGS} mappings, the most "
                "reactions Discord allows on a message. Remove one first.",
                ephemeral=True,
            )
            return

        await service.add_mapping(
            panel_id=panel.id,
            emoji=emoji_str,
            emoji_id=emoji_id,
            role_id=role.id,
            display_name=display_name,
            guild_name=interaction.guild.name,
        )
        await session.commit()

    emoji_display = format_emoji_display(emoji=emoji_str, emoji_id=emoji_id)
    await interaction.response.send_message(
        f"Added mapping: {emoji_display} -> {role.mention}",
        ephemeral=True,
    )

    await send_panel_edited_audit(
        guild=interaction.guild, config=config, panel=panel, member=member
    )


async def handle_remove_role(
    *,
    cog: RolesCogHandlers,
    interaction: discord.Interaction,
    panel_name: str,
    emoji: str,
) -> None:
    """Remove an emoji-role mapping from a panel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        panel_name (str): Panel name.
        emoji (str): Emoji to remove.
    """
    if not interaction.guild:
        return

    config = await cog._get_config(interaction.guild.id)
    member = await require_manager(interaction=interaction, config=config)
    if member is None:
        return

    emoji_str, emoji_id = parse_emoji(emoji)

    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)

        panel = await service.get_by_name(guild_id=interaction.guild.id, name=panel_name)
        if not panel:
            await interaction.response.send_message(
                config.get(ConfigKey.NOT_FOUND_TEXT) or "Panel not found.",
                ephemeral=True,
            )
            return

        if not panel.find_mapping_by_emoji(emoji_str, emoji_id):
            await interaction.response.send_message(
                f"Emoji {emoji} is not mapped in this panel.",
                ephemeral=True,
            )
            return

        await service.remove_mapping(
            panel_id=panel.id,
            emoji=emoji_str,
            emoji_id=emoji_id,
            guild_name=interaction.guild.name,
        )
        await session.commit()

    await interaction.response.send_message(
        f"Removed mapping for {emoji}",
        ephemeral=True,
    )

    await send_panel_edited_audit(
        guild=interaction.guild, config=config, panel=panel, member=member
    )
