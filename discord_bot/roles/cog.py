"""Reaction roles cog for self-assignable roles.

The cog owns the per-guild command registration, the event listeners and the
caches; the work is done by the ``reactions``, ``notifications``,
``autocomplete`` and ``handlers`` modules, which receive the cog through the
``RolesCogHandlers`` protocol.
"""

import logging
from typing import Any, override

import discord
from discord import app_commands
from discord.ext import commands

from discord_bot.bot import DiscordBot
from discord_bot.common.cogs import GuildCommandCog
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.utils import KeyedLocks, TTLCache, choose_command_name
from discord_bot.roles import autocomplete, emoji, notifications, reactions
from discord_bot.roles.config import COG_NAME, ROLES_CONFIG_SCHEMA
from discord_bot.roles.enums import ConfigKey
from discord_bot.roles.handlers import mappings, panels, posting
from discord_bot.roles.models import ReactionPanel

logger = logging.getLogger(__name__)

# Reactions fire for every message in a guild, so the enabled flag + config and
# the set of posted panel messages are cached per guild. Both are invalidated
# explicitly on toggle / config / panel changes; the TTL only bounds staleness
# if a notification is missed.
_PANEL_MESSAGES_CACHE_TTL_SECONDS = 300.0

DEFAULT_COMMAND_PREFIX = "roles"


class RolesCog(GuildCommandCog):
    """Cog for reaction role management."""

    command_registration_keys = frozenset({ConfigKey.COMMAND_PREFIX})

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the roles cog.

        Args:
            bot (DiscordBot): Bot instance.
        """
        super().__init__(bot=bot, cog_name=COG_NAME, label="roles")
        # User locks to prevent race conditions
        self._user_locks = KeyedLocks()
        # Posted panel messages per guild, for the reaction hot path
        self._panel_messages_cache: TTLCache[int, frozenset[tuple[int, int]]] = TTLCache(
            ttl_seconds=_PANEL_MESSAGES_CACHE_TTL_SECONDS
        )

    def invalidate_panel_cache(self, guild_id: int) -> None:
        """Drop the cached set of posted panel messages for a guild.

        Call after a panel is posted, unposted or deleted (from bot commands or
        the web dashboard) so reactions on it are recognized immediately.

        Args:
            guild_id (int): Guild whose panels changed.
        """
        self._panel_messages_cache.invalidate(guild_id)

    # ===== DYNAMIC COMMAND REGISTRATION =====

    @override
    async def _register_guild_commands(self, guild: discord.Guild) -> None:
        """Register roles commands for a guild.

        Args:
            guild: Discord guild
        """
        config = await self._config_if_enabled(guild)
        if config is None:
            return
        old_prefix = self._registered_commands.get(guild.id, {}).get("prefix")
        prefix = choose_command_name(
            tree=self.bot.tree,
            guild=guild,
            configured=config.get(ConfigKey.COMMAND_PREFIX),
            default=DEFAULT_COMMAND_PREFIX,
            current=old_prefix,
        )
        if prefix is None or prefix == old_prefix:
            return  # Nothing registrable, or already registered with same prefix

        # Create command group (validates the name before touching the old group)
        group = app_commands.Group(
            name=prefix,
            description="Manage reaction role panels",
            guild_ids=[guild.id],
        )

        # Unregister old commands if prefix changed
        if old_prefix:
            await self._unregister_guild_commands(guild)
        if guild.id not in self._registered_commands:
            self._registered_commands[guild.id] = {}

        # Add subcommands
        self._add_create_command(group)
        self._add_add_role_command(group)
        self._add_remove_role_command(group)
        self._add_post_command(group)
        self._add_refresh_command(group)
        self._add_delete_command(group)
        self._add_list_command(group)
        self._add_info_command(group)

        self.bot.tree.add_command(group, guild=guild)
        self._registered_commands[guild.id] = {"prefix": prefix}
        logger.info(f"[{guild.name}] Roles commands registered with prefix: /{prefix}")

    def _add_create_command(self, group: app_commands.Group) -> None:
        """Add create subcommand to group."""

        @group.command(name="create", description="Create a new reaction role panel")
        @app_commands.describe(
            name="Name for the panel (unique within guild)",
            channel="Channel where the panel will be posted",
            panel_type="Type of panel behavior",
        )
        @app_commands.choices(
            panel_type=[
                app_commands.Choice(name="Toggle (add/remove on react)", value="toggle"),
                app_commands.Choice(name="Exclusive (only one role)", value="exclusive"),
                app_commands.Choice(name="Verify (one-time selection)", value="verify"),
            ]
        )
        async def create_cmd(
            interaction: discord.Interaction,
            name: str,
            channel: discord.TextChannel,
            panel_type: str = "toggle",
        ) -> None:
            await self._handle_create(interaction, name, channel, panel_type)

    def _add_add_role_command(self, group: app_commands.Group) -> None:
        """Add add_role subcommand to group."""

        @group.command(name="add_role", description="Add an emoji-role mapping to a panel")
        @app_commands.describe(
            panel="Panel name",
            emoji="Emoji to use for the reaction",
            role="Role to assign when reacted",
            display_name="Optional display name for the role option",
        )
        @app_commands.autocomplete(panel=self.panel_autocomplete)
        async def add_role_cmd(
            interaction: discord.Interaction,
            panel: str,
            emoji: str,
            role: discord.Role,
            display_name: str | None = None,
        ) -> None:
            await self._handle_add_role(interaction, panel, emoji, role, display_name)

    def _add_remove_role_command(self, group: app_commands.Group) -> None:
        """Add remove_role subcommand to group."""

        @group.command(name="remove_role", description="Remove an emoji-role mapping from a panel")
        @app_commands.describe(
            panel="Panel name",
            emoji="Emoji to remove",
        )
        @app_commands.autocomplete(panel=self.panel_autocomplete)
        async def remove_role_cmd(
            interaction: discord.Interaction,
            panel: str,
            emoji: str,
        ) -> None:
            await self._handle_remove_role(interaction, panel, emoji)

    def _add_post_command(self, group: app_commands.Group) -> None:
        """Add post subcommand to group."""

        @group.command(name="post", description="Post a panel to its configured channel")
        @app_commands.describe(panel="Panel name to post")
        @app_commands.autocomplete(panel=self.panel_autocomplete)
        async def post_cmd(
            interaction: discord.Interaction,
            panel: str,
        ) -> None:
            await self._handle_post(interaction, panel)

    def _add_refresh_command(self, group: app_commands.Group) -> None:
        """Add refresh subcommand to group."""

        @group.command(name="refresh", description="Update a posted panel's embed and reactions")
        @app_commands.describe(panel="Panel name to refresh")
        @app_commands.autocomplete(panel=self.panel_autocomplete)
        async def refresh_cmd(
            interaction: discord.Interaction,
            panel: str,
        ) -> None:
            await self._handle_refresh(interaction, panel)

    def _add_delete_command(self, group: app_commands.Group) -> None:
        """Add delete subcommand to group."""

        @group.command(name="delete", description="Delete a reaction role panel")
        @app_commands.describe(panel="Panel name to delete")
        @app_commands.autocomplete(panel=self.panel_autocomplete)
        async def delete_cmd(
            interaction: discord.Interaction,
            panel: str,
        ) -> None:
            await self._handle_delete(interaction, panel)

    def _add_list_command(self, group: app_commands.Group) -> None:
        """Add list subcommand to group."""

        @group.command(name="list", description="List all reaction role panels")
        async def list_cmd(interaction: discord.Interaction) -> None:
            await self._handle_list(interaction)

    def _add_info_command(self, group: app_commands.Group) -> None:
        """Add info subcommand to group."""

        @group.command(name="info", description="Show details of a reaction role panel")
        @app_commands.describe(panel="Panel name")
        @app_commands.autocomplete(panel=self.panel_autocomplete)
        async def info_cmd(
            interaction: discord.Interaction,
            panel: str,
        ) -> None:
            await self._handle_info(interaction, panel)

    # ===== EVENT LISTENERS =====

    @override
    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop guild commands, cached config and the cached panel messages.

        Args:
            guild (discord.Guild): Guild the bot left.
        """
        await super().on_guild_remove(guild)
        self._panel_messages_cache.invalidate(guild.id)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        """Handle reaction add events.

        Args:
            payload (discord.RawReactionActionEvent): Raw reaction event payload.
        """
        if self.bot.user and payload.user_id == self.bot.user.id:
            return
        if not payload.guild_id:
            return
        await self._handle_reaction(payload, is_add=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        """Handle reaction remove events.

        Args:
            payload (discord.RawReactionActionEvent): Raw reaction event payload.
        """
        if self.bot.user and payload.user_id == self.bot.user.id:
            return
        if not payload.guild_id:
            return
        await self._handle_reaction(payload, is_add=False)

    # ===== REACTIONS (see roles.reactions) =====

    async def _handle_reaction(self, payload: discord.RawReactionActionEvent, is_add: bool) -> None:
        """Process a reaction event on a posted panel.

        Args:
            payload (discord.RawReactionActionEvent): Raw reaction event payload.
            is_add (bool): True if the reaction was added, False if removed.
        """
        await reactions.handle_reaction(cog=self, payload=payload, is_add=is_add)

    async def _process_reaction(
        self,
        payload: discord.RawReactionActionEvent,
        guild: discord.Guild,
        is_add: bool,
    ) -> None:
        """Apply a reaction on a posted panel, under the user lock.

        Args:
            payload (discord.RawReactionActionEvent): Raw reaction event payload.
            guild (discord.Guild): Discord guild.
            is_add (bool): True if the reaction was added, False if removed.
        """
        await reactions.process_reaction(cog=self, payload=payload, guild=guild, is_add=is_add)

    async def _handle_toggle(
        self,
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
        await reactions.handle_toggle(
            panel=panel, guild=guild, member=member, role=role, is_add=is_add, config=config
        )

    async def _handle_exclusive(
        self,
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
        await reactions.handle_exclusive(
            panel=panel,
            guild=guild,
            member=member,
            role=role,
            is_add=is_add,
            config=config,
            channel_id=channel_id,
            message_id=message_id,
        )

    async def _handle_verify(
        self,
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
        await reactions.handle_verify(
            panel=panel,
            guild=guild,
            member=member,
            role=role,
            is_add=is_add,
            config=config,
            channel_id=channel_id,
            message_id=message_id,
            emoji=emoji,
            user_id=user_id,
        )

    def _mapping_to_partial_emoji(self, mapping: dict[str, Any]) -> discord.PartialEmoji | None:
        """Convert a role mapping to the emoji that selects it.

        Args:
            mapping (dict[str, Any]): Role mapping dict.

        Returns:
            discord.PartialEmoji | None: The emoji, or None when the mapping has none.
        """
        return emoji.mapping_to_partial_emoji(mapping)

    def _parse_emoji(self, emoji_input: str) -> tuple[str, int | None]:
        """Parse an emoji input string.

        Args:
            emoji_input (str): Emoji string (unicode or <:name:id>).

        Returns:
            tuple[str, int | None]: (emoji_name, emoji_id or None).
        """
        return emoji.parse_emoji(emoji_input)

    async def _remove_user_reaction(
        self,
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
        await reactions.remove_user_reaction(
            guild=guild,
            channel_id=channel_id,
            message_id=message_id,
            emoji=emoji,
            user_id=user_id,
        )

    # ===== NOTIFICATIONS (see roles.notifications) =====

    async def _on_role_added(
        self,
        panel: ReactionPanel,
        guild: discord.Guild,
        member: discord.Member,
        role: discord.Role,
        config: dict[str, Any],
    ) -> None:
        """Notify a role gained through a panel.

        Args:
            panel (ReactionPanel): Reaction panel.
            guild (discord.Guild): Discord guild.
            member (discord.Member): Member who gained the role.
            role (discord.Role): Role added.
            config (dict[str, Any]): Cog configuration.
        """
        await notifications.on_role_added(
            panel=panel, guild=guild, member=member, role=role, config=config
        )

    async def _on_role_removed(
        self,
        panel: ReactionPanel,
        guild: discord.Guild,
        member: discord.Member,
        role: discord.Role,
        config: dict[str, Any],
    ) -> None:
        """Notify a role lost through a panel.

        Args:
            panel (ReactionPanel): Reaction panel.
            guild (discord.Guild): Discord guild.
            member (discord.Member): Member who lost the role.
            role (discord.Role): Role removed.
            config (dict[str, Any]): Cog configuration.
        """
        await notifications.on_role_removed(
            panel=panel, guild=guild, member=member, role=role, config=config
        )

    async def _send_missing_role_dm(
        self,
        panel: ReactionPanel,
        guild: discord.Guild,
        member: discord.Member,
    ) -> None:
        """DM a member who reacted without the panel's required role.

        Args:
            panel (ReactionPanel): Reaction panel.
            guild (discord.Guild): Discord guild.
            member (discord.Member): Member to DM.
        """
        await notifications.send_missing_role_dm(cog=self, panel=panel, guild=guild, member=member)

    async def _send_audit_message(
        self,
        guild: discord.Guild,
        channel_id: int,
        message: str,
    ) -> None:
        """Send a message to the audit channel.

        Args:
            guild (discord.Guild): Discord guild.
            channel_id (int): Audit channel ID.
            message (str): Message to send.
        """
        await notifications.send_audit_message(guild=guild, channel_id=channel_id, message=message)

    # ===== AUTOCOMPLETE =====

    async def panel_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        """Suggest the guild's panel names matching the typed text.

        Args:
            interaction (discord.Interaction): Discord interaction.
            current (str): Current input value.

        Returns:
            list[app_commands.Choice[str]]: Matching panel choices.
        """
        return await autocomplete.panel_autocomplete(
            cog=self, interaction=interaction, current=current
        )

    # ===== COMMAND HANDLERS (see roles.handlers) =====

    async def _handle_create(
        self,
        interaction: discord.Interaction,
        name: str,
        channel: discord.TextChannel,
        panel_type: str,
    ) -> None:
        """Create a new reaction role panel.

        Args:
            interaction (discord.Interaction): Discord interaction.
            name (str): Panel name.
            channel (discord.TextChannel): Target channel.
            panel_type (str): Panel type value.
        """
        await panels.handle_create(
            cog=self, interaction=interaction, name=name, channel=channel, panel_type=panel_type
        )

    async def _handle_add_role(
        self,
        interaction: discord.Interaction,
        panel_name: str,
        emoji: str,
        role: discord.Role,
        display_name: str | None,
    ) -> None:
        """Add an emoji-role mapping to a panel.

        Args:
            interaction (discord.Interaction): Discord interaction.
            panel_name (str): Panel name.
            emoji (str): Emoji string.
            role (discord.Role): Role to assign when reacted.
            display_name (str | None): Optional display name for the option.
        """
        await mappings.handle_add_role(
            cog=self,
            interaction=interaction,
            panel_name=panel_name,
            emoji=emoji,
            role=role,
            display_name=display_name,
        )

    async def _handle_remove_role(
        self,
        interaction: discord.Interaction,
        panel_name: str,
        emoji: str,
    ) -> None:
        """Remove an emoji-role mapping from a panel.

        Args:
            interaction (discord.Interaction): Discord interaction.
            panel_name (str): Panel name.
            emoji (str): Emoji to remove.
        """
        await mappings.handle_remove_role(
            cog=self, interaction=interaction, panel_name=panel_name, emoji=emoji
        )

    async def _handle_post(self, interaction: discord.Interaction, panel_name: str) -> None:
        """Post a panel to its configured channel.

        Args:
            interaction (discord.Interaction): Discord interaction.
            panel_name (str): Panel name.
        """
        await posting.handle_post(cog=self, interaction=interaction, panel_name=panel_name)

    async def _handle_refresh(self, interaction: discord.Interaction, panel_name: str) -> None:
        """Update the embed and reactions of a posted panel.

        Args:
            interaction (discord.Interaction): Discord interaction.
            panel_name (str): Panel name.
        """
        await posting.handle_refresh(cog=self, interaction=interaction, panel_name=panel_name)

    async def _handle_delete(self, interaction: discord.Interaction, panel_name: str) -> None:
        """Delete a panel and its posted message.

        Args:
            interaction (discord.Interaction): Discord interaction.
            panel_name (str): Panel name.
        """
        await panels.handle_delete(cog=self, interaction=interaction, panel_name=panel_name)

    async def _handle_list(self, interaction: discord.Interaction) -> None:
        """List the guild's reaction role panels.

        Args:
            interaction (discord.Interaction): Discord interaction.
        """
        await panels.handle_list(cog=self, interaction=interaction)

    async def _handle_info(self, interaction: discord.Interaction, panel_name: str) -> None:
        """Show the details of a panel.

        Args:
            interaction (discord.Interaction): Discord interaction.
            panel_name (str): Panel name.
        """
        await panels.handle_info(cog=self, interaction=interaction, panel_name=panel_name)


async def setup(bot: DiscordBot) -> None:
    """Load the roles cog.

    Args:
        bot (DiscordBot): Bot instance.
    """
    get_config_schema_service().register_schema(ROLES_CONFIG_SCHEMA)
    await bot.add_cog(RolesCog(bot))
    logger.info("RolesCog loaded")


async def teardown(bot: DiscordBot) -> None:
    """Unload the roles cog.

    Args:
        bot (DiscordBot): Bot instance.
    """
    cog = bot.get_cog("RolesCog")
    if cog and isinstance(cog, RolesCog):
        for guild_id in list(cog._registered_commands.keys()):
            guild = bot.get_guild(guild_id)
            if guild:
                await cog._unregister_guild_commands(guild)
    get_config_schema_service().unregister_schema(COG_NAME)
    logger.info("RolesCog unloaded")
