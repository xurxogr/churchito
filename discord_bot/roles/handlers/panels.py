"""Panel lifecycle and inspection commands: create, delete, list and info."""

import discord

from discord_bot.common.utils import delete_message, utc_timestamp
from discord_bot.roles.access import require_manager
from discord_bot.roles.cog_protocol import RolesCogHandlers
from discord_bot.roles.enums import ConfigKey
from discord_bot.roles.formatters import build_panel_placeholder_data, format_mappings_display
from discord_bot.roles.models import PanelType, ReactionPanel
from discord_bot.roles.notifications import send_configured_audit
from discord_bot.roles.service import ReactionRolesService, panel_name_locks

MAX_PANEL_NAME_LENGTH = 100


async def handle_create(
    *,
    cog: RolesCogHandlers,
    interaction: discord.Interaction,
    name: str,
    channel: discord.TextChannel,
    panel_type: str,
) -> None:
    """Create a new reaction role panel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        name (str): Panel name, unique within the guild.
        channel (discord.TextChannel): Channel the panel will be posted to.
        panel_type (str): Panel type value.
    """
    if not interaction.guild:
        return

    config = await cog._get_config(interaction.guild.id)
    member = await require_manager(interaction=interaction, config=config)
    if member is None:
        return

    if len(name) > MAX_PANEL_NAME_LENGTH:
        await interaction.response.send_message(
            f"Panel name must be {MAX_PANEL_NAME_LENGTH} characters or less.",
            ephemeral=True,
        )
        return

    # Serialized per guild: see panel_name_locks
    async with (
        panel_name_locks.acquire(interaction.guild.id),
        cog.bot.database.session() as session,
    ):
        service = ReactionRolesService(session)

        existing = await service.get_by_name(guild_id=interaction.guild.id, name=name)
        if existing:
            await interaction.response.send_message(
                f"A panel named **{name}** already exists.",
                ephemeral=True,
            )
            return

        panel = await service.create_panel(
            guild_id=interaction.guild.id,
            channel_id=channel.id,
            name=name,
            panel_type=PanelType(panel_type),
            created_by=member.id,
            guild_name=interaction.guild.name,
        )
        await session.commit()

    prefix = config.get(ConfigKey.COMMAND_PREFIX, "roles")
    await interaction.response.send_message(
        f"Panel **{name}** created! Use `/{prefix} add_role` to add emoji-role "
        f"mappings, then `/{prefix} post` to post it to {channel.mention}.",
        ephemeral=True,
    )

    await send_configured_audit(
        guild=interaction.guild,
        config=config,
        enabled_key=ConfigKey.AUDIT_PANEL_CREATED,
        template_key=ConfigKey.AUDIT_PANEL_CREATED_MSG,
        data=build_panel_placeholder_data(panel=panel, guild=interaction.guild, user=member),
    )


async def handle_delete(
    *, cog: RolesCogHandlers, interaction: discord.Interaction, panel_name: str
) -> None:
    """Delete a panel and its posted message.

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

    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)

        panel = await service.get_by_name(guild_id=interaction.guild.id, name=panel_name)
        if panel:
            await service.delete(panel_id=panel.id, guild_name=interaction.guild.name)
            await session.commit()

    if not panel:
        await interaction.response.send_message(
            config.get(ConfigKey.NOT_FOUND_TEXT) or "Panel not found.",
            ephemeral=True,
        )
        return

    cog.invalidate_panel_cache(interaction.guild.id)

    # The row is gone and the session closed; now remove the posted message
    # (missing or forbidden is tolerated)
    if panel.message_id:
        await delete_message(
            guild=interaction.guild,
            channel_id=panel.channel_id,
            message_id=panel.message_id,
        )

    await interaction.response.send_message(
        f"Panel **{panel_name}** deleted.",
        ephemeral=True,
    )

    await send_configured_audit(
        guild=interaction.guild,
        config=config,
        enabled_key=ConfigKey.AUDIT_PANEL_DELETED,
        template_key=ConfigKey.AUDIT_PANEL_DELETED_MSG,
        data={"panel_name": panel_name, "user_mention": member.mention},
    )


def _panel_summary_field(*, panel: ReactionPanel, guild: discord.Guild) -> str:
    """Describe a panel in one list entry.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.

    Returns:
        str: Field value for the list embed.
    """
    channel = guild.get_channel(panel.channel_id)
    channel_name = channel.mention if channel else f"<#{panel.channel_id}>"
    status = "Posted" if panel.message_id else "Not posted"
    return "\n".join(
        [
            f"Type: {panel.panel_type}",
            f"Channel: {channel_name}",
            f"Mappings: {len(panel.role_mappings)}",
            f"Status: {status}",
        ]
    )


async def handle_list(*, cog: RolesCogHandlers, interaction: discord.Interaction) -> None:
    """List the guild's reaction role panels.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
    """
    if not interaction.guild:
        return

    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)
        panels = await service.get_all_for_guild(interaction.guild.id)

    if not panels:
        await interaction.response.send_message(
            "No reaction role panels found.",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title="Reaction Role Panels",
        color=discord.Color.blurple(),
    )
    for panel in panels:
        embed.add_field(
            name=panel.name,
            value=_panel_summary_field(panel=panel, guild=interaction.guild),
            inline=True,
        )

    await interaction.response.send_message(embed=embed, ephemeral=True)


def _build_info_embed(*, panel: ReactionPanel, guild: discord.Guild) -> discord.Embed:
    """Build the detail embed of a panel.

    Args:
        panel (ReactionPanel): Reaction panel.
        guild (discord.Guild): Discord guild.

    Returns:
        discord.Embed: Panel details.
    """
    channel = guild.get_channel(panel.channel_id)
    channel_name = channel.mention if channel else f"<#{panel.channel_id}>"

    creator = guild.get_member(panel.created_by)
    creator_str = creator.mention if creator else f"<@{panel.created_by}>"

    embed = discord.Embed(
        title=f"Panel: {panel.name}",
        color=discord.Color.blurple(),
    )
    embed.add_field(name="Type", value=panel.panel_type, inline=True)
    embed.add_field(name="Channel", value=channel_name, inline=True)
    embed.add_field(
        name="Status",
        value="Posted" if panel.message_id else "Not posted",
        inline=True,
    )
    embed.add_field(name="Created by", value=creator_str, inline=True)
    embed.add_field(
        name="Created at",
        value=f"<t:{utc_timestamp(panel.created_at)}:R>",
        inline=True,
    )

    dm_settings = []
    if panel.dm_on_missing_role:
        dm_settings.append("Missing role DM")
    if panel.dm_on_role_change:
        dm_settings.append("Role change DM")
    embed.add_field(
        name="DM Settings",
        value=", ".join(dm_settings) if dm_settings else "None",
        inline=True,
    )

    if panel.required_roles:
        role_mentions = []
        for role_id in panel.required_roles:
            role = guild.get_role(role_id)
            role_mentions.append(role.mention if role else f"<@&{role_id}>")
        embed.add_field(
            name="Required Roles",
            value=", ".join(role_mentions),
            inline=False,
        )

    mappings_display = format_mappings_display(mappings=panel.role_mappings, guild=guild)
    embed.add_field(name="Mappings", value=mappings_display, inline=False)
    return embed


async def handle_info(
    *, cog: RolesCogHandlers, interaction: discord.Interaction, panel_name: str
) -> None:
    """Show the details of a panel.

    Args:
        cog (RolesCogHandlers): Roles cog.
        interaction (discord.Interaction): Discord interaction.
        panel_name (str): Panel name.
    """
    if not interaction.guild:
        return

    config = await cog._get_config(interaction.guild.id)

    async with cog.bot.database.session() as session:
        service = ReactionRolesService(session)
        panel = await service.get_by_name(guild_id=interaction.guild.id, name=panel_name)

    if not panel:
        await interaction.response.send_message(
            config.get(ConfigKey.NOT_FOUND_TEXT) or "Panel not found.",
            ephemeral=True,
        )
        return

    embed = _build_info_embed(panel=panel, guild=interaction.guild)
    await interaction.response.send_message(embed=embed, ephemeral=True)
