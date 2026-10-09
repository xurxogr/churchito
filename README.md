# Discord Bot

![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

Discord bot with user verification system, role management, stockpile tracking, and web administration panel.

**Last Updated:** 2026-10-09

## Features

- **User Verification** - Screenshot-based verification with optional OCR integration
- **User Purge** - Bulk role management and inactive user cleanup
- **Stockpile Management** - Inventory tracking with embeds and configurable notifications
- **Auto-Name** - Automatic username management based on rules
- **Reaction Roles** - Toggle, exclusive and verify panels, also editable from the dashboard
- **Derived Roles** - Role rules (implies, requires, incompatible) applied on member updates
- **Wars** - `/war start|end|status` with announcements and war events for other modules
- **Activity** - Voice time per war in tracked channels, with roles granted by voice hours
- **Game per Server** - Foxhole, Anvil or none; modules, options and faction choices follow it
- **Web Dashboard** - FastAPI-based configuration interface with OAuth2 authentication
- **Database** - Async SQLAlchemy 2.0 (SQLite or PostgreSQL)
- **Clean Architecture** - Framework-agnostic services, thin cogs
- **Event Bus** - Decoupled inter-service communication
- **High Test Coverage** - Comprehensive pytest test suite (97%+, enforced by `fail_under` in pyproject.toml)

## Quick Start

```bash
# Clone and install
git clone <repo>
cd discord-bot
python3.14 -m venv venv && source venv/bin/activate
pip install -e ".[dev]"

# Configure (option 1: environment variables)
export BOT__TOKEN="YOUR_BOT_TOKEN"

# Configure (option 2: JSON file)
mkdir -p ~/.config/discord-bot
cp docs/config/config.example.json ~/.config/discord-bot/config.json
# Edit config.json with your token

# For web dashboard (optional)
export WEB__ENABLED="true"
export WEB__SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export WEB__CLIENT_ID="YOUR_CLIENT_ID"
export WEB__CLIENT_SECRET="YOUR_CLIENT_SECRET"

# Run migrations
alembic upgrade head

# Run the bot
discord-bot
```

## Configuration

Configuration can be set via:
1. **Environment variables** (highest priority)
2. **`.env` file** in working directory
3. **JSON file** at `~/.config/discord-bot/config.json`

See [docs/config/config.example.json](docs/config/config.example.json) for a complete example.

### Environment Variables

<!-- AUTO-GENERATED: From discord_bot/common/core/settings/ -->

| Variable | Description | Default |
|----------|-------------|---------|
| `BOT__TOKEN` | Discord bot token | (required) |
| `BOT__COMMAND_PREFIX` | Command prefix | `!` |
| `BOT__OWNER_ID` | Bot owner ID | `null` |
| `BOT__EVENT_LOOP_WARNING_THRESHOLD` | Event loop delay in seconds that triggers a warning | `0.5` |
| `DATABASE__URL` | Database connection URL | `sqlite+aiosqlite:///data/bot.db` |
| `DATABASE__ECHO` | Log SQL queries | `false` |
| `DATABASE__POOL_RECYCLE` | Seconds before a pooled connection is recycled | `3600` |
| `WEB__ENABLED` | Enable web dashboard | `false` |
| `WEB__HOST` | Web server host | `0.0.0.0` |
| `WEB__PORT` | Web server port | `8000` |
| `WEB__ROOT_PATH` | Path prefix when served behind a reverse proxy | (empty) |
| `WEB__SECRET_KEY` | Session secret key, 32+ random characters, never a placeholder | (required if web with `HTTPS_ONLY`; auto-generated per process otherwise) |
| `WEB__CLIENT_ID` | Discord OAuth2 Client ID | (required if web) |
| `WEB__CLIENT_SECRET` | Discord OAuth2 Client Secret | (required if web) |
| `WEB__REDIRECT_URI` | OAuth2 callback URI | `http://localhost:8000/auth/callback` |
| `WEB__OWNER_IDS` | Admin user IDs (JSON array) | `[]` |
| `WEB__HTTPS_ONLY` | HTTPS-only cookies | `true` |
| `WEB__SESSION_MAX_AGE` | Session lifetime in seconds | `7200` |
| `WEB__TRUSTED_HOSTS` | Proxies whose forwarded headers are trusted (JSON array); `*` logs a warning | `["127.0.0.1"]` |
| `WEB__RATE_LIMIT_ENABLED` | In-memory rate limiting (per process, not shared between workers) | `true` |
| `VERIFICATION__API_URL` | OCR verification API URL | (empty) |
| `VERIFICATION__API_KEY` | OCR verification API key, sent as `X-API-Key` | (empty) |
| `VERIFICATION__API_TIMEOUT` | API timeout in seconds | `30` |
| `VERIFICATION__SYNC_URL` | War sync URL; when empty it is derived from `API_URL` replacing `/verify` with `/sync` | (empty) |
| `COGS__<NAME>` | Load the cog (`VERIFICATION`, `AUTONAME`, `PURGE`, `STOCKPILE`, `ROLES`, `DERIVED_ROLES`, `WARS`, `ACTIVITY`); a disabled cog has no commands and no dashboard section | `true` |
| `HEALTH__INTERVAL_MINUTES` | Minutes between self-checks of loaded cogs and guild commands against Discord, with automatic repair; `0` disables, minimum `5` | `0` |
| `HEALTH__GATEWAY_TIMEOUT_MINUTES` | Minutes the Discord gateway may stay disconnected before the process exits so the container restarts it; `0` disables | `10` |
| `LOGGING__LOG_LEVEL` | Log level | `INFO` |
| `LOGGING__LOG_FILE` | Log file path | `null` |
| `LOGGING__ROTATE_LOGS` | Rotate the log file at midnight | `false` |
| `LOGGING__LOG_RETENTION_DAYS` | Days of rotated logs to keep; `0` keeps all | `30` |
| `LOGGING__LOGGERS` | Per-logger levels (JSON object) | `{}` |
| `PURGE__TEST_MODE_ALLOWED` | Allow the purge test mode; `false` disables it for every guild | `false` |

<!-- END AUTO-GENERATED -->

### Database

SQLite is used by default. For PostgreSQL:

```bash
export DATABASE__URL="postgresql+asyncpg://user:pass@localhost/dbname"
```

## Modules

### Verification

Screenshot-based user verification system:

- Verification panel with buttons (member/ally)
- DM instructions to users
- Mod channel with configurable embeds
- Optional OCR API integration for automatic verification
  - Per-reason auto-rejection toggles (6 configurable rejection reasons)
  - Check faction, shard, regiment, name matching, screenshot age, API validity
- Foxhole: 2 screenshots read by the OCR API; Anvil: 1 screenshot reviewed by moderators
  (the OCR only reads Foxhole). Messages use `{screenshot_count}`
- Faction choices follow the server's game; shard options only exist on Foxhole (LIVE or none)
- User verification history
- Pending verification tracker
- Race condition protection for rapid interaction clicks

### Purge

Bulk user and role management:

- Purge users without specific roles
- Purge by inactivity
- Moderator confirmation before execution
- Result logging

### Stockpile

Inventory and stockpile management (Foxhole only):

- Create, update, and delete stockpiles with commands
- Display stockpiles in formatted embeds
- Configurable notifications on stockpile changes
- Config sections: General, Display, Notifications
- Placeholder support for customization

### Reaction Roles

Emoji-based role assignment system:

- Reaction-triggered role assignment
- Custom emoji support
- Per-server configuration

### Auto-Name

Automatic username management:

- Rule-based automatic renaming
- Per-server configuration

### Derived Roles

Role rules evaluated on every member update:

- `implies`, `requires` and `incompatible` rules between a trigger role and a target role
- Cascading changes with a pass limit, and conflict validation when rules are saved
- Periodic resync of the whole guild and an audit channel

### Wars

War lifecycle per server, behind configurable roles:

- `/war start <number> <faction> [date]`, `/war end <winner> [date]`, `/war status` (group name configurable)
- Faction and winner choices are the factions of the server's game; the war faction is independent of
  the faction required by Verification
- One active war per server; war numbers must increase and dates cannot be in the future
- Configurable announcements
- Emits war start and end events used by Verification (enable on start, API sync) and Activity

### Activity

Voice activity per war:

- Counts voice time in tracked channels, each with a tag, while a war is active
- Deafened members never count; muted members count unless `count_muted` is off
- Grants roles by voice hours (optionally per tag) and removes them never, at war end or at war start

### Web Dashboard

Administration interface at `http://localhost:8000`:

- Discord OAuth2 authentication
- Per-server module configuration
- Per-server game: switches off the modules the game doesn't support and hides the options it doesn't use
- Embed editor with preview
- Role and channel management

## Architecture

<!-- AUTO-GENERATED: From docs/CODEMAPS/INDEX.md -->

```
discord_bot/
├── __main__.py, bot.py   # Process, startup, guild reconcile, error handling
├── common/               # Shared: settings, models, services, event bus, utils, GuildCommandCog
├── health/               # Self-check with drift repair, gateway watchdog, /health status
├── i18n/                 # Translations (en, es) for the dashboard and config schemas
├── verification/         # Screenshot/OCR member verification
├── purge/                # War-end / global member purge with mod votes
├── stockpile/            # Stockpile codes per hex/city
├── roles/                # Reaction-role panels
├── derived_roles/        # Role implies/requires/incompatible rules
├── autoname/             # Nickname formatting on role change
├── wars/                 # /war start|end|status, war events
├── activity/             # Voice time per war + roles by voice hours
└── web/                  # FastAPI dashboard (config only)
```

<!-- END AUTO-GENERATED -->

### Design Principles

- **Framework-agnostic services** - Business logic doesn't depend on Discord
- **Thin cogs** - Only handle Discord I/O, delegate to services
- **Event bus** - Decoupled communication between modules
- **Typed configuration** - Pydantic for validation and settings
- **IDOR prevention** - Non-sequential public IDs (NanoID) for external interfaces

## Documentation

| Document | Description |
|----------|-------------|
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, testing, code standards |
| [RUNBOOK.md](RUNBOOK.md) | Deployment, monitoring, troubleshooting |
| [docs/CODEMAPS/](docs/CODEMAPS/) | Architecture documentation for AI context |

### Codemaps

Token-lean architecture documentation optimized for AI assistants:

- [INDEX.md](docs/CODEMAPS/INDEX.md) - Project overview and entry points
- [architecture.md](docs/CODEMAPS/architecture.md) - System design, service boundaries
- [backend.md](docs/CODEMAPS/backend.md) - Web API routes, middleware chain
- [cogs.md](docs/CODEMAPS/cogs.md) - Discord bot modules, event handlers
- [data.md](docs/CODEMAPS/data.md) - Database schema, models, migrations
- [dependencies.md](docs/CODEMAPS/dependencies.md) - External services, integrations

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests (coverage is collected and gated by default, see pyproject.toml)
pytest

# HTML coverage report
pytest --cov-report=html

# Linting
ruff check .

# Type checking
mypy discord_bot

# Formatting
ruff format .

# Security audit
pip-audit
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for detailed development guidelines.

## Deployment

See [RUNBOOK.md](RUNBOOK.md) for:

- Docker deployment with PostgreSQL
- Production security configuration
- Health checks and monitoring
- Database backup and maintenance
- Troubleshooting common issues

### Quick Docker Deploy

```bash
# Create config
cp .env.example .env
cp docs/config/config.example.json config.json
# Edit both files with your values (docker-compose also mounts ./purge.json)

# Start services
docker-compose up -d

# Check status
docker-compose ps
docker-compose logs bot
```

## License

MIT
