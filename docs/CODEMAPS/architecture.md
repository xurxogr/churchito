# Architecture

<!-- Generated: 2026-10-09 | Files scanned: 220 | Token estimate: ~900 -->

## Process
```
python -m discord_bot
  └ main() ── AppSettings (env > JSON config > defaults)
       ├ DiscordBot(commands.Bot) ──┐  shared DatabaseService
       └ uvicorn(create_app) ───────┘  app.state.bot = live bot
```
Single process, one asyncio loop. Web reads the bot's guild cache directly (`app.state.bot`).

## Startup (bot.py)
```
setup_hook: register BOT_CONFIG_SCHEMA → database.initialize → alembic upgrade head
            → _load_cogs (settings.cogs.enabled_extensions(), COG_EXTENSIONS order)
            → tree.on_error → _monitor_event_loop → HealthChecker? → GatewayWatchdog?
on_ready:   _reconcile_guilds (every ready) → tree.sync() once → emit BOT_READY
```
Cog order: verification, autoname, purge, stockpile, roles, derived_roles, wars, activity.
Each can be switched off process-wide in the `cogs` settings block (never loaded).

## Layers
```
Discord event / slash cmd ─► Cog (listener, thin) ─► handlers/*.py (via Protocol)
                                                    ─► Service (AsyncSession) ─► ORM
Dashboard POST ─► router ─► ConfigService.set_value(s) ─► commit
                         ─► cog.on_config_changed / on_cog_toggled (web/cog_notifications.py)
```

## Event Bus (common/services/event_bus.py)
In-process pub/sub, handlers dispatched as tasks; payloads are plain dicts (no ORM).
| Event | Emitter | Subscribers |
|-------|---------|-------------|
| BOT_READY / BOT_SHUTDOWN | bot.py | — |
| WAR_STARTED | wars/handlers/start.py | verification (war_sync + war_state), activity (open sessions, WAR_START role removal) |
| WAR_ENDED | wars/handlers/end.py | verification (war_sync + war_state), activity (close sessions, WAR_END removal / grant roles) |
Payload: `wars/events.py:war_event_payload()` → war_id, guild_id, name, number, faction, winner_faction, started_*/ended_*.

## Per-Guild Config
```
CogConfigSchema (cog/config.py) ─register─► ConfigSchemaService (global registry)
guild_configs(guild_id, cog_name, key, JSON value)  ◄─ ConfigService get/set/get_all_config
guild_cogs_enabled(guild_id, cog_name, enabled)     ◄─ is_cog_enabled / set_cog_enabled
CogConfigCache / TTLCache ─ per-cog snapshot, invalidated on on_config_changed
```
Option types: string, textarea, integer, boolean, channel, role, channel_list, role_list,
text_choice, table (cols: string/textarea/integer/boolean/choice/role/channel/voice_channel/voice_channel_or_category), embed, embed_sections.
`get_locked_options()` on a cog greys out options in the dashboard.

## Game per Guild (common/enums/game.py)
`Game` none | foxhole | anvil, stored in bot settings (`bot`/`game`, default Foxhole) → `ConfigService.get_game`.
- Cog: `CogConfigSchema.games` → `supports_game`; unsupported cogs are switched off on game change
  (`web/game_cogs.py:apply_game_change`) and can't be enabled. Stockpile = Foxhole; verification, wars = both; the rest = any game.
- Option: `ConfigOption.games` (hide), `choices_by_game`, `placeholder_games` → `for_game(game)`;
  `schema.options_for_game` (dashboard) · `effective_config` (cogs read defaults for values the game doesn't fit;
  stored values kept). `Faction.for_game(game)`: Warden/Colonial · Remnants/Ancients/Pagans.

## Cog Lifecycle Hooks (convention)
`cog_load/cog_unload` (subscribe bus, start loops) · `on_ready` → `_start` ·
`on_guild_join/remove` · `on_cog_toggled(guild, enabled)` · `on_config_changed(guild, keys)`.
`common/cogs/guild_command_cog.py:GuildCommandCog` implements per-guild slash command
register/unregister/sync + `recover_guild_commands` (used by wars, purge, stockpile, roles).

## Resilience
- `health/checker.py:HealthChecker` — every `health.interval_minutes`: reload missing extensions,
  compare cog-registered commands ↔ tree ↔ Discord per guild, resync with backoff
- `health/watchdog.py:GatewayWatchdog` — exits process if gateway down > `gateway_timeout_minutes`
- `bot._on_app_command_error` — stale command → ack + schedule per-guild recovery
- Shared utils: `KeyedLocks` (per guild/user), `BackgroundTasks`, `GuildScheduler`, `command_sync`

## In-Memory State (rebuilt on start)
verification: screenshot timers, user locks · purge: scheduler restore · activity: `_war_ids`,
`_open` sessions (DB recovery `close_stale_sessions`) · derived_roles: GuildScheduler.
