"""Activity cog: counts the time members spend in tracked voice channels during a war.

The cog remembers one open session per member in memory and keeps the
database in step: a session opens when a member starts counting in a tagged
channel, closes when they stop, and every open session is flushed on a
fixed interval so hours are visible before the member leaves. Wars are
followed through the ``WAR_STARTED`` / ``WAR_ENDED`` events.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, override

import discord
from discord.ext import commands, tasks

from discord_bot.activity import role_sync, roles, text, tracking
from discord_bot.activity.config import (
    ACTIVITY_CONFIG_SCHEMA,
    COG_NAME,
    FLUSH_INTERVAL_MINUTES,
    TEXT_CREDIT_MINUTES,
)
from discord_bot.activity.enums import ConfigKey, RoleRemoval
from discord_bot.activity.roles import RoleTargets
from discord_bot.activity.service import ActivityService
from discord_bot.activity.tags import tag_modes
from discord_bot.activity.tracking import OpenSession, Placement
from discord_bot.bot import DiscordBot
from discord_bot.common.enums.event_type import EventType
from discord_bot.common.enums.game import GAME_KEY, Game
from discord_bot.common.services.cog_config_cache import CogConfigCache
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.utils import KeyedLocks
from discord_bot.wars.service import WarService

logger = logging.getLogger(__name__)

# Config keys whose change re-evaluates who is counting in the guild
TRACKING_KEYS = frozenset(
    {
        ConfigKey.TAGS,
        ConfigKey.TRACKED_CHANNELS,
        ConfigKey.COUNT_MUTED,
        ConfigKey.COUNT_OTHER_GAMES,
        GAME_KEY,
    }
)
# Config keys whose change re-evaluates the activity roles
ROLE_KEYS = frozenset({ConfigKey.TAGS, ConfigKey.ROLE_RULES})


class ActivityCog(commands.Cog):
    """Cog that tracks voice presence per war."""

    def __init__(self, bot: DiscordBot) -> None:
        """Initialize the activity cog.

        Args:
            bot (DiscordBot): Bot instance
        """
        self.bot = bot
        self._config_cache = CogConfigCache(database=bot.database, cog_name=COG_NAME)
        # Active war per guild, kept current by the war events
        self._war_ids: dict[int, int] = {}
        # Game each guild plays, dropped whenever its configuration changes
        self._games: dict[int, Game] = {}
        # Last text credit: {guild_id: {user_id: {tag: when}}}
        self._text_credits: dict[int, dict[int, dict[str, datetime]]] = {}
        # Open sessions: {guild_id: {user_id: {tag: OpenSession}}}
        self._open: dict[int, dict[int, dict[str, OpenSession]]] = {}
        # One lock per guild so a voice event, a war event and a config
        # change never interleave their open/close pairs
        self._guild_locks = KeyedLocks()
        self._flush_started = False
        self._recovered = False

    def get_locked_options(self) -> dict[str, dict[str, Any]]:
        """Get options locked by deployment configuration.

        Without the presence intent members' games are unknown, so the
        option that filters them out is locked.

        Returns:
            dict[str, dict[str, Any]]: Map of key -> {locked, reason}
        """
        if self.bot.intents.presences:
            return {}
        return {
            ConfigKey.COUNT_OTHER_GAMES: {
                "locked": True,
                "reason": "Needs the presence intent, disabled by the system administrator",
            }
        }

    # ===== LIFECYCLE =====

    @override
    async def cog_load(self) -> None:
        """Subscribe to war events and start tracking if the bot is already ready."""
        self.bot.event_bus.subscribe(event_type=EventType.WAR_STARTED, handler=self._on_war_started)
        self.bot.event_bus.subscribe(event_type=EventType.WAR_ENDED, handler=self._on_war_ended)
        if not self._flush_started:
            self.flush_loop.start()
            self._flush_started = True
        if self.bot.is_ready():
            await self._start()

    @override
    async def cog_unload(self) -> None:
        """Close every open session and stop following wars."""
        self.bot.event_bus.unsubscribe(
            event_type=EventType.WAR_STARTED, handler=self._on_war_started
        )
        self.bot.event_bus.unsubscribe(event_type=EventType.WAR_ENDED, handler=self._on_war_ended)
        if self._flush_started:
            self.flush_loop.cancel()
            self._flush_started = False
        await self._close_everything()

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """Recover state once the guilds are available."""
        await self._start()

    async def _start(self) -> None:
        """Close sessions left open by a crash, then count whoever is already in voice."""
        if not self._recovered:
            self._recovered = True
            async with self.bot.database.session() as session:
                stale = await ActivityService(session).close_stale_sessions()
                await session.commit()
            if stale:
                logger.info(f"Activity: closed {stale} session(s) left open by a previous run")
        for guild in self.bot.guilds:
            try:
                await self._resync_guild(guild)
            except Exception as e:
                logger.error(f"[{guild.name}] Error starting activity tracking: {e}")

    async def _close_everything(self) -> None:
        """Close every open session of every guild (shutdown)."""
        now = datetime.now(UTC)
        async with self.bot.database.session() as session:
            closed = await ActivityService(session).close_all_open_sessions(now)
            await session.commit()
        self._open.clear()
        if closed:
            logger.info(f"Activity: closed {closed} open session(s) on shutdown")

    # ===== CONFIG HELPERS =====

    async def _is_cog_enabled(self, guild_id: int) -> bool:
        """Check if the cog is enabled for a guild (cached).

        Args:
            guild_id (int): Guild ID

        Returns:
            bool: True if the cog is enabled
        """
        return (await self._config_cache.get(guild_id)).enabled

    async def _get_config(self, guild_id: int) -> dict[str, Any]:
        """Get all cog configuration for a guild (cached).

        Args:
            guild_id (int): Guild ID

        Returns:
            dict[str, Any]: Cog configuration
        """
        return (await self._config_cache.get(guild_id)).config

    async def _active_war_id(self, guild_id: int) -> int | None:
        """Active war of a guild, reading the database the first time.

        Args:
            guild_id (int): Guild ID

        Returns:
            int | None: War ID, or None without an active war
        """
        if guild_id in self._war_ids:
            return self._war_ids[guild_id]
        async with self.bot.database.session() as session:
            war = await WarService(session).get_active_war(guild_id)
        if war is None:
            return None
        self._war_ids[guild_id] = war.id
        return war.id

    async def _required_game(self, *, guild_id: int, config: dict[str, Any]) -> Game | None:
        """The guild's game when members visibly playing another one must not count.

        Args:
            guild_id (int): Guild ID
            config (dict[str, Any]): Cog configuration of the guild

        Returns:
            Game | None: The guild's game, or None when whatever members play counts
        """
        if config.get(ConfigKey.COUNT_OTHER_GAMES) or not self.bot.intents.presences:
            return None
        if guild_id not in self._games:
            async with self.bot.database.session() as session:
                self._games[guild_id] = await ConfigService(session).get_game(guild_id)
        game = self._games[guild_id]
        return None if game == Game.NONE else game

    # ===== VOICE EVENTS =====

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ) -> None:
        """Open, close or move the member's session after a voice change.

        Args:
            member (discord.Member): Member whose voice state changed
            before (discord.VoiceState): Previous state
            after (discord.VoiceState): Current state
        """
        if member.bot:
            return
        guild = member.guild
        if not await self._is_cog_enabled(guild.id):
            return
        war_id = await self._active_war_id(guild.id)
        if war_id is None:
            return
        config = await self._get_config(guild.id)
        tags = tracking.tracked_tags(config)
        if not tracking.is_in_tracked_channel(before, tags) and not tracking.is_in_tracked_channel(
            after, tags
        ):
            return
        await self._update_member(member=member, war_id=war_id, voice=after, config=config)

    @commands.Cog.listener()
    async def on_presence_update(self, before: discord.Member, after: discord.Member) -> None:
        """Pause or resume counting when a member in voice starts or stops a game.

        Args:
            before (discord.Member): Member before the presence change
            after (discord.Member): Member after the presence change
        """
        if after.bot or after.voice is None:
            return
        if tracking.playing_names(before.activities) == tracking.playing_names(after.activities):
            return
        guild = after.guild
        if not await self._is_cog_enabled(guild.id):
            return
        war_id = await self._active_war_id(guild.id)
        if war_id is None:
            return
        config = await self._get_config(guild.id)
        if config.get(ConfigKey.COUNT_OTHER_GAMES):
            return
        if not tracking.is_in_tracked_channel(after.voice, tracking.tracked_tags(config)):
            return
        await self._update_member(member=after, war_id=war_id, voice=after.voice, config=config)

    async def _update_member(
        self,
        *,
        member: discord.Member,
        war_id: int,
        voice: discord.VoiceState | None,
        config: dict[str, Any],
    ) -> None:
        """Re-evaluate one member and bring their session in line.

        Args:
            member (discord.Member): Member to evaluate
            war_id (int): Active war
            voice (discord.VoiceState | None): Member's current voice state
            config (dict[str, Any]): Cog configuration of the guild
        """
        guild = member.guild
        tags = tracking.tracked_tags(config)
        placement = tracking.placement_for(
            voice=voice,
            tags=tags,
            count_muted=bool(config.get(ConfigKey.COUNT_MUTED)),
            activities=member.activities,
            required_game=await self._required_game(guild_id=guild.id, config=config),
        )
        async with self._guild_locks.acquire(guild.id):
            async with self.bot.database.session() as session:
                service = ActivityService(session)
                await self._apply_placement(
                    service=service,
                    guild=guild,
                    war_id=war_id,
                    user_id=member.id,
                    placement=placement,
                    participant=tracking.is_in_tracked_channel(voice, tags),
                )
                await session.commit()

    async def _apply_placement(
        self,
        *,
        service: ActivityService,
        guild: discord.Guild,
        war_id: int,
        user_id: int,
        placement: Placement | None,
        participant: bool,
    ) -> None:
        """Bring the member's open sessions, one per tag, in line with where they count now.

        Args:
            service (ActivityService): Service bound to the caller's transaction
            guild (discord.Guild): Guild of the member
            war_id (int): Active war
            user_id (int): Member
            placement (Placement | None): Channel and tags to count under, or None
            participant (bool): Whether the member sits in a tracked channel (muted or not)
        """
        now = datetime.now(UTC)
        if participant:
            await service.register_participant(war_id=war_id, user_id=user_id, now=now)
        open_sessions = self._open.setdefault(guild.id, {})
        current = open_sessions.get(user_id, {})
        changes = tracking.session_changes(current=current, placement=placement)
        if not changes.close and not changes.open:
            return
        for closing in changes.close:
            await service.close_session(session_id=closing.session_id, ended_at=now)
            logger.debug(f"[{guild.name}] Activity: session closed for {user_id} ({closing.tag})")
        remaining = {
            tag: open_session
            for tag, open_session in current.items()
            if open_session not in changes.close
        }
        opened: dict[str, OpenSession] = {}
        if placement is not None:
            for tag in sorted(changes.open):
                row = await service.open_session(
                    war_id=war_id,
                    user_id=user_id,
                    tag=tag,
                    channel_id=placement.channel_id,
                    channel_name=placement.channel_name,
                    started_at=now,
                )
                opened[tag] = OpenSession(
                    session_id=row.id, channel_id=placement.channel_id, tag=tag
                )
                logger.debug(f"[{guild.name}] Activity: session opened for {user_id} ({tag})")
        sessions = {**remaining, **opened}
        if sessions:
            open_sessions[user_id] = sessions
        else:
            open_sessions.pop(user_id, None)

    # ===== TEXT EVENTS =====

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Credit minutes to a member who writes in a tracked text channel.

        Args:
            message (discord.Message): Message received
        """
        if not text.counts_as_activity(message) or message.guild is None:
            return
        guild = message.guild
        channel_id = text.tracked_channel_id(message.channel)
        if channel_id is None or not await self._is_cog_enabled(guild.id):
            return
        war_id = await self._active_war_id(guild.id)
        if war_id is None:
            return
        config = await self._get_config(guild.id)
        channel_tags = tracking.tracked_tags(config, ConfigKey.TRACKED_TEXT_CHANNELS).get(
            channel_id, frozenset()
        )
        if not channel_tags:
            return
        await self._credit_message(
            guild=guild,
            war_id=war_id,
            user_id=message.author.id,
            channel_id=channel_id,
            channel_tags=channel_tags,
        )

    async def _credit_message(
        self,
        *,
        guild: discord.Guild,
        war_id: int,
        user_id: int,
        channel_id: int,
        channel_tags: frozenset[str],
    ) -> None:
        """Store the credits a message earns, once per tag and cooldown.

        Args:
            guild (discord.Guild): Guild of the message
            war_id (int): Active war
            user_id (int): Member who wrote
            channel_id (int): Tracked text channel
            channel_tags (frozenset[str]): Tags of the channel
        """
        now = datetime.now(UTC)
        async with self._guild_locks.acquire(guild.id):
            last_credits = self._text_credits.setdefault(guild.id, {}).get(user_id, {})
            due = text.tags_due(
                tags=channel_tags,
                last_credits=last_credits,
                voice_tags=frozenset(self._open.get(guild.id, {}).get(user_id, {})),
                now=now,
                cooldown=timedelta(minutes=TEXT_CREDIT_MINUTES),
            )
            if not due:
                return
            async with self.bot.database.session() as session:
                service = ActivityService(session)
                await service.register_participant(war_id=war_id, user_id=user_id, now=now)
                for tag in sorted(due):
                    await service.add_text_credit(
                        war_id=war_id,
                        user_id=user_id,
                        tag=tag,
                        channel_id=channel_id,
                        minutes=TEXT_CREDIT_MINUTES,
                        credited_at=now,
                    )
                await session.commit()
            self._text_credits[guild.id][user_id] = {**last_credits, **dict.fromkeys(due, now)}
        logger.debug(f"[{guild.name}] Activity: text credit for {user_id} ({sorted(due)})")

    # ===== GUILD RESYNC =====

    async def _resync_guild(self, guild: discord.Guild) -> None:
        """Re-evaluate everyone in the guild's voice channels against the config.

        Used at startup, when a war starts and when the tracking configuration
        or the enabled flag changes. Members no longer counting get their
        session closed; members now counting get one opened.

        Args:
            guild (discord.Guild): Guild to re-evaluate
        """
        async with self._guild_locks.acquire(guild.id):
            enabled = await self._is_cog_enabled(guild.id)
            war_id = await self._active_war_id(guild.id) if enabled else None
            if war_id is None:
                await self._close_guild_sessions(guild)
                return
            config = await self._get_config(guild.id)
            tags = tracking.tracked_tags(config)
            count_muted = bool(config.get(ConfigKey.COUNT_MUTED))
            required_game = await self._required_game(guild_id=guild.id, config=config)
            present: dict[int, tuple[Placement | None, bool]] = {}
            for channel in guild.voice_channels:
                if not tracking.tags_for_channel(channel=channel, tags=tags):
                    continue
                for member in channel.members:
                    if member.bot or member.voice is None:
                        continue
                    placement = tracking.placement_for(
                        voice=member.voice,
                        tags=tags,
                        count_muted=count_muted,
                        activities=member.activities,
                        required_game=required_game,
                    )
                    present[member.id] = (placement, True)
            for user_id in list(self._open.get(guild.id, {})):
                present.setdefault(user_id, (None, False))
            async with self.bot.database.session() as session:
                service = ActivityService(session)
                for user_id, (placement, participant) in present.items():
                    await self._apply_placement(
                        service=service,
                        guild=guild,
                        war_id=war_id,
                        user_id=user_id,
                        placement=placement,
                        participant=participant,
                    )
                await session.commit()
            counting = sum(1 for placement, _ in present.values() if placement is not None)
            logger.info(f"[{guild.name}] Activity: {counting} member(s) counting in voice")

    async def _close_guild_sessions(self, guild: discord.Guild) -> None:
        """Close every session the cog keeps open for a guild.

        Args:
            guild (discord.Guild): Guild whose sessions end
        """
        by_member = self._open.pop(guild.id, {})
        open_sessions = [
            open_session for sessions in by_member.values() for open_session in sessions.values()
        ]
        if not open_sessions:
            return
        now = datetime.now(UTC)
        async with self.bot.database.session() as session:
            service = ActivityService(session)
            for open_session in open_sessions:
                await service.close_session(session_id=open_session.session_id, ended_at=now)
            await session.commit()
        logger.info(f"[{guild.name}] Activity: {len(open_sessions)} session(s) closed")

    # ===== WAR EVENTS =====

    async def _on_war_started(self, data: dict[str, Any]) -> None:
        """Start counting in the guild whose war just started.

        Args:
            data (dict[str, Any]): Event payload emitted by the wars cog
        """
        guild = self.bot.get_guild(data.get("guild_id", 0))
        if guild is None:
            return
        self._war_ids[guild.id] = int(data["war_id"])
        if await self._is_cog_enabled(guild.id):
            await self._take_roles_back(guild=guild, moment=RoleRemoval.WAR_START)
        await self._resync_guild(guild)

    async def _on_war_ended(self, data: dict[str, Any]) -> None:
        """Close every session of the war that just ended.

        Sessions are closed by war in the database (not only the ones kept in
        memory) so nothing stays open for a finished war.

        Args:
            data (dict[str, Any]): Event payload emitted by the wars cog
        """
        guild_id = int(data.get("guild_id", 0))
        war_id = int(data["war_id"])
        async with self._guild_locks.acquire(guild_id):
            self._war_ids.pop(guild_id, None)
            self._open.pop(guild_id, None)
            self._text_credits.pop(guild_id, None)
            async with self.bot.database.session() as session:
                closed = await ActivityService(session).close_open_sessions(
                    war_id=war_id, ended_at=datetime.now(UTC)
                )
                await session.commit()
        logger.info(f"Activity: war '{data.get('name')}' ended, {closed} session(s) closed")
        guild = self.bot.get_guild(guild_id)
        if guild is None or not await self._is_cog_enabled(guild.id):
            return
        if not await self._take_roles_back(guild=guild, moment=RoleRemoval.WAR_END):
            await self._apply_role_rules(guild=guild, war_id=war_id)

    # ===== PERIODIC FLUSH =====

    @tasks.loop(minutes=FLUSH_INTERVAL_MINUTES)
    async def flush_loop(self) -> None:
        """Persist the running duration of every open session."""
        await self._flush_all()

    @flush_loop.before_loop
    async def before_flush(self) -> None:
        """Wait for the bot to be ready before the first flush."""
        await self.bot.wait_until_ready()

    async def _flush_all(self) -> None:
        """Refresh the minutes of the open sessions of every guild with a war."""
        now = datetime.now(UTC)
        for guild_id, war_id in list(self._war_ids.items()):
            try:
                if self._open.get(guild_id):
                    async with self.bot.database.session() as session:
                        await ActivityService(session).flush_open_sessions(war_id=war_id, now=now)
                        await session.commit()
                guild = self.bot.get_guild(guild_id)
                if guild is not None and await self._is_cog_enabled(guild_id):
                    await self._apply_role_rules(guild=guild, war_id=war_id)
            except Exception as e:
                logger.error(f"Activity: error flushing sessions of guild {guild_id}: {e}")

    # ===== ACTIVITY ROLES =====

    async def _apply_role_rules(self, *, guild: discord.Guild, war_id: int) -> None:
        """Grant the roles members reached and, on ladder tags, take back the lower steps.

        Args:
            guild (discord.Guild): Guild to evaluate
            war_id (int): War whose minutes count
        """
        config = await self._get_config(guild.id)
        rules = roles.role_rules(config)
        if not rules:
            return
        modes = tag_modes(config)
        targets: list[RoleTargets] = []
        async with self.bot.database.session() as session:
            service = ActivityService(session)
            for tag in sorted({rule.tag for rule in rules}):
                minutes = await service.minutes_by_user(war_id=war_id, tag=tag)
                targets.append(
                    roles.role_targets(
                        rules=[rule for rule in rules if rule.tag == tag],
                        mode=modes[tag],
                        minutes_by_user=minutes,
                    )
                )
        for target in targets:
            # Grant first so a member climbing a ladder is never left without a role
            for role_id, user_ids in target.grant.items():
                await self._grant_rule_role(guild=guild, role_id=role_id, user_ids=user_ids)
            for role_id, user_ids in target.revoke.items():
                role = guild.get_role(role_id)
                if role is None:
                    continue
                removed = await role_sync.revoke_role(
                    guild=guild, role=role, user_ids=set(user_ids)
                )
                if removed:
                    logger.info(
                        f"[{guild.name}] Activity: '{role.name}' removed from {removed} "
                        f"member(s) who reached a higher step"
                    )

    async def _grant_rule_role(
        self, *, guild: discord.Guild, role_id: int, user_ids: frozenset[int]
    ) -> None:
        """Give a rule's role to the members who earned it.

        Args:
            guild (discord.Guild): Guild of the role
            role_id (int): Role to grant
            user_ids (frozenset[int]): Members who earned it
        """
        role = guild.get_role(role_id)
        if role is None:
            logger.warning(f"[{guild.name}] Activity: role {role_id} no longer exists")
            return
        report = await role_sync.grant_role(guild=guild, role=role, user_ids=set(user_ids))
        if report.changed or report.failed:
            logger.info(
                f"[{guild.name}] Activity: '{role.name}' granted to {report.granted}, "
                f"{report.already} already had it, {report.failed} failed"
            )

    async def _take_roles_back(self, *, guild: discord.Guild, moment: RoleRemoval) -> bool:
        """Remove every rule role from everyone, if the guild chose this moment for it.

        Args:
            guild (discord.Guild): Guild whose roles are taken back
            moment (RoleRemoval): The moment being reached (war start or war end)

        Returns:
            bool: True when the roles were taken back at this moment
        """
        config = await self._get_config(guild.id)
        if config.get(ConfigKey.ROLE_REMOVAL) != moment:
            return False
        for role_id in {rule.role_id for rule in roles.role_rules(config)}:
            role = guild.get_role(role_id)
            if role is None:
                continue
            removed = await role_sync.remove_role_from_everyone(guild=guild, role=role)
            logger.info(f"[{guild.name}] Activity: '{role.name}' removed from {removed} member(s)")
        return True

    @commands.Cog.listener()
    async def on_guild_channel_update(
        self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel
    ) -> None:
        """Re-evaluate who counts when a voice channel moves to another category.

        A channel tracked through its category starts or stops counting when it
        is dragged in or out of it, without anyone changing their voice state.

        Args:
            before (discord.abc.GuildChannel): Channel before the update
            after (discord.abc.GuildChannel): Channel after the update
        """
        if not isinstance(after, discord.VoiceChannel):
            return
        if before.category_id == after.category_id or not after.members:
            return
        await self._resync_guild(after.guild)

    # ===== CONFIG CHANGE CALLBACKS =====

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        """Drop the guild's state when the bot leaves it.

        Args:
            guild (discord.Guild): Guild the bot left
        """
        async with self._guild_locks.acquire(guild.id):
            await self._close_guild_sessions(guild)
        self._war_ids.pop(guild.id, None)
        self._games.pop(guild.id, None)
        self._text_credits.pop(guild.id, None)
        self._config_cache.invalidate(guild.id)

    async def on_cog_toggled(self, guild: discord.Guild, enabled: bool) -> None:
        """Start or stop counting when the cog is enabled or disabled.

        Args:
            guild (discord.Guild): Guild where the state changed
            enabled (bool): True if enabled, False if disabled
        """
        self._config_cache.invalidate(guild.id)
        logger.info(f"[{guild.name}] Activity {'enabled' if enabled else 'disabled'}")
        await self._resync_guild(guild)

    async def on_config_changed(self, guild: discord.Guild, keys: list[str]) -> None:
        """Re-evaluate who counts when the tracking options change.

        Args:
            guild (discord.Guild): Guild where config changed
            keys (list[str]): Configuration keys that changed
        """
        self._config_cache.invalidate(guild.id)
        self._games.pop(guild.id, None)
        if set(keys) & TRACKING_KEYS:
            await self._resync_guild(guild)
        if set(keys) & ROLE_KEYS and await self._is_cog_enabled(guild.id):
            war_id = await self._active_war_id(guild.id)
            if war_id is not None:
                await self._apply_role_rules(guild=guild, war_id=war_id)


async def setup(bot: DiscordBot) -> None:
    """Load the activity cog.

    Args:
        bot (DiscordBot): Bot instance
    """
    get_config_schema_service().register_schema(ACTIVITY_CONFIG_SCHEMA)
    await bot.add_cog(ActivityCog(bot))
    logger.info("ActivityCog loaded")


async def teardown(bot: DiscordBot) -> None:
    """Unload the activity cog.

    Args:
        bot (DiscordBot): Bot instance
    """
    get_config_schema_service().unregister_schema(COG_NAME)
    logger.info("ActivityCog unloaded")
