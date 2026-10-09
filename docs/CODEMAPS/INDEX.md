# Codemaps Index

<!-- Generated: 2026-10-09 | Files scanned: 220 | Token estimate: ~650 -->

Discord bot (discord.py 2.x) + FastAPI config dashboard in one process.
Python 3.14, SQLAlchemy 2.0 async, Alembic, Pydantic 2. ~37.6k lines in `discord_bot/`, 133 test files.

## Entry Points
- `discord_bot/__main__.py` → `main()`: load settings → `DiscordBot` → TaskGroup(bot, uvicorn web)
- `discord_bot/bot.py` → `DiscordBot.setup_hook()`: schema registry, DB init, `alembic upgrade head`, load cogs, health tasks
- `discord_bot/web/app.py` → `create_app(settings, db, bot)`

## Codemaps
| File | Read for |
|------|----------|
| architecture.md | Process layout, startup, event bus, config flow, cog lifecycle |
| cogs.md | Every cog: commands, listeners, loops, events, key modules |
| backend.md | Web routes, middleware, auth/access, config form pipeline |
| data.md | Tables, relationships, indexes, migration chain |
| dependencies.md | Packages, Discord/OCR/Steam APIs, settings, deploy |

## Package Map
```
discord_bot/
  bot.py, __main__.py   process, startup, guild reconcile, error handling
  common/               shared: settings, models (guild*), services, utils, GuildCommandCog
  health/               HealthChecker (drift repair), GatewayWatchdog, status
  i18n/                 I18nService + locales/{en,es}.json, SchemaTranslator
  verification/         screenshot/OCR member verification (largest cog, ~50 files)
  purge/                war-end / global member purge with mod votes
  stockpile/            Foxhole stockpile codes per hex/city
  roles/                reaction-role panels (also editable from web)
  derived_roles/        role implies/requires/incompatible rules
  autoname/             nickname formatting on role change
  wars/                 /war start|end|status, emits WAR_STARTED/WAR_ENDED
  activity/             voice time per war + roles by voice hours
  web/                  FastAPI dashboard (config only)
```

## Conventions
- Cog = thin Discord I/O; `service.py` = DB; pure logic in `engine.py`/`tracking.py`/`roles.py`…
- Handlers receive the cog through a `typing.Protocol` (`*/cog_protocol.py`), never the concrete class
- Each cog registers a `CogConfigSchema` in `setup()`; per-guild values live in `guild_configs`
- Command names and gating roles are config options, not hardcoded

## Recent Changes (since 2026-05-17)
- New cogs: `wars`, `activity`, `derived_roles`; `i18n` package; `health` package
- `/war start|end` emit events → verification syncs OCR API + optional `follow_war_state`; activity opens/closes voice tracking
- New tables: `wars`, `war_participants`, `voice_sessions`
- TABLE option columns gain `voice_channel` type
- Per-guild game (none/Foxhole/Anvil): cogs, options, choices and placeholders follow it (architecture.md)
- `/war start` requires number + faction; Anvil verification asks 1 screenshot and skips the OCR
