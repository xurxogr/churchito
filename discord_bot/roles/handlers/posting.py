"""Panel message commands: post and refresh."""

import logging

import discord

from discord_bot.roles.access import require_manager
from discord_bot.roles.cog_protocol import RolesCogHandlers
from discord_bot.roles.emoji import mapping_to_partial_emoji
from discord_bot.roles.enums import ConfigKey
from discord_bot.roles.formatters import build_panel_embed
from discord_bot.roles.models import ReactionPanel
from discord_bot.roles.notifications import send_panel_edited_audit
from discord_bot.roles.service import ReactionRolesService, panel_post_locks

logger = logging.getLogger(__name__)


async def _add_panel_reactions(
    *, message: discord.Message, panel: ReactionPanel, guild: discord.Guild
) -> None:
    """Add one reaction per mapping to a panel message, tolerating failures.

    Args:
        message (discord.Message): Posted panel message.
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild, for the log line.
    """
    for mapping in panel.role_mappings:
        emoji = mapping_to_partial_emoji(mapping)
        if not emoji:
            continue
        try:
            await message.add_reaction(emoji)
        except discord.HTTPException as e:
            logger.warning(f"[{guild.name}] Failed to add reaction: {e}")


async def handle_post(
    *, cog: RolesCogHandlers, interaction: discord.Interaction, panel_name: str
) -> None:
    """Post a panel to its configured channel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        panel_name (str): Panel name.
    """
    if not interaction.guild:
        return

    config = await cog._get_config(interaction.guild.id)
    member = await require_manager(interaction=interaction, config=config)
    if member is None:
        return

    # Serialized per guild with the dashboard: see panel_post_locks
    async with (
        panel_post_locks.acquire(interaction.guild.id),
        cog.bot.database.session() as session,
    ):
        service = ReactionRolesService(session)

        panel = await service.get_by_name(guild_id=interaction.guild.id, name=panel_name)
        if not panel:
            await interaction.response.send_message(
                config.get(ConfigKey.NOT_FOUND_TEXT) or "Panel not found.",
                ephemeral=True,
            )
            return

        if panel.message_id:
            await interaction.response.send_message(
                f"Panel **{panel_name}** is already posted. Use `refresh` to update it.",
                ephemeral=True,
            )
            return

        if not panel.role_mappings:
            await interaction.response.send_message(
                "Add at least one emoji-role mapping before posting.",
                ephemeral=True,
            )
            return

        channel = interaction.guild.get_channel(panel.channel_id)
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "Target channel not found or not a text channel.",
                ephemeral=True,
            )
            return

        # Sending the embed plus one request per reaction takes a moment
        await interaction.response.defer(ephemeral=True)

        embed = build_panel_embed(panel=panel, guild=interaction.guild)

        try:
            message = await channel.send(embed=embed)
            await _add_panel_reactions(message=message, panel=panel, guild=interaction.guild)

            await service.set_message_id(
                panel_id=panel.id, message_id=message.id, guild_name=interaction.guild.name
            )
            await session.commit()
            cog.invalidate_panel_cache(interaction.guild.id)

            await interaction.followup.send(
                f"Panel **{panel_name}** posted to {channel.mention}!",
                ephemeral=True,
            )

        except discord.Forbidden:
            await interaction.followup.send(
                "Cannot send message to that channel - check permissions.",
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"[{interaction.guild.name}] Error posting panel: {e}")
            await interaction.followup.send(
                "An error occurred while posting the panel.",
                ephemeral=True,
            )


async def handle_refresh(
    *, cog: RolesCogHandlers, interaction: discord.Interaction, panel_name: str
) -> None:
    """Update the embed and reactions of a posted panel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        panel_name (str): Panel name.
    """
    if not interaction.guild:
        return

    config = await cog._get_config(interaction.guild.id)
    member = await require_manager(interaction=interaction, config=config)
    if member is None:
        return

    # Only the lookup needs the database; the session is closed before the
    # long chain of Discord calls (fetch, edit, one request per reaction)
    async with cog.bot.database.session() as session:
        panel = await ReactionRolesService(session).get_by_name(
            guild_id=interaction.guild.id, name=panel_name
        )

    if not panel:
        await interaction.response.send_message(
            config.get(ConfigKey.NOT_FOUND_TEXT) or "Panel not found.",
            ephemeral=True,
        )
        return

    if not panel.message_id:
        await interaction.response.send_message(
            f"Panel **{panel_name}** is not posted yet. Use `post` first.",
            ephemeral=True,
        )
        return

    channel = interaction.guild.get_channel(panel.channel_id)
    if not isinstance(channel, discord.TextChannel):
        await interaction.response.send_message(
            "Target channel not found.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)

    try:
        message = await channel.fetch_message(panel.message_id)

        embed = build_panel_embed(panel=panel, guild=interaction.guild)
        await message.edit(embed=embed)

        await message.clear_reactions()
        await _add_panel_reactions(message=message, panel=panel, guild=interaction.guild)

        await interaction.followup.send(
            f"Panel **{panel_name}** refreshed!",
            ephemeral=True,
        )

        await send_panel_edited_audit(
            guild=interaction.guild, config=config, panel=panel, member=member
        )

    except discord.NotFound:
        await _unpost_missing_panel(
            cog=cog, interaction=interaction, guild=interaction.guild, panel=panel
        )
    except discord.Forbidden:
        await interaction.followup.send(
            "Cannot edit that message - check permissions.",
            ephemeral=True,
        )


async def _unpost_missing_panel(
    *,
    cog: RolesCogHandlers,
    interaction: discord.Interaction,
    guild: discord.Guild,
    panel: ReactionPanel,
) -> None:
    """Clear the stale message ID of a panel whose message is gone.

    The posted message was deleted by hand or by a purge. ``post`` refuses
    to run while the ID is set, so keeping it would lock the panel out of
    both commands and force a trip to the dashboard.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Deferred interaction.
        guild (discord.Guild): Discord guild.
        panel (ReactionPanel): Panel whose message was not found.
    """
    async with cog.bot.database.session() as session:
        await ReactionRolesService(session).set_message_id(
            panel_id=panel.id, message_id=None, guild_name=guild.name
        )
        await session.commit()
    cog.invalidate_panel_cache(guild.id)
    await interaction.followup.send(
        "Panel message not found - it may have been deleted. "
        "The panel is now unposted; use `post` to create a new one.",
        ephemeral=True,
    )
