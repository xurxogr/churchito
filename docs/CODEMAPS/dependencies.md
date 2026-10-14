# Dependencies

<!-- Generated: 2026-10-09 | Files scanned: 220 | Token estimate: ~700 -->

## Runtime (pyproject.toml)
| Package | Use |
|---------|-----|
| discord.py ≥2.3 | Gateway, slash commands, views |
| pydantic / pydantic-settings | Settings, config schemas, models (`extra="forbid"`) |
| sqlalchemy[asyncio] 2.0, alembic | ORM, migrations |
| aiosqlite / asyncpg / psycopg[binary] | SQLite default / PostgreSQL |
| httpx | OCR API, Steam, OAuth (`SharedAsyncClient`) |
| pillow | Welcome card rendering (verification) |
| nanoid | `public_id` |
| fastapi 0.138.1, uvicorn, jinja2, python-multipart, itsdangerous | Dashboard |
Dev: pytest (+asyncio, cov, xdist), mypy, ruff 0.15.20, pre-commit, vulture, pip-audit.

## External Services
```
Discord Gateway/REST ── discord.py (Intents.default + members, message_content, emojis_and_stickers)
Discord OAuth2       ── web/auth/oauth.py  (discord.com/api/v10, /oauth2/authorize, /oauth2/token)
Verification OCR API ── verification/api_client.py
                        call_verification_api (2 screenshots → player info, X-API-Key)
                        Foxhole only (`screenshots.OCR_GAMES`); no game param yet.
                        Anvil support needs OCR work first, then add it to OCR_GAMES
                        sync_war  (POST resolved_sync_url on WAR_STARTED/ENDED)
Steam Community      ── verification/steam_client.py check_steam_profile_private
```
Game data: `common/utils/game_data.py` (hex/city list, bundled `discord_bot/data/hex_cities.json`).

## Settings (common/core/settings/, env `SECTION__KEY`, JSON `~/.config/discord-bot/config.json`)
| Block | Keys (main) |
|-------|-------------|
| bot | token, command_prefix, owner_id, event_loop_warning_threshold, presences_intent (privileged, opt-in) |
| database | url (sqlite / postgres), echo, pool_recycle |
| web | enabled, host, port, root_path, secret_key, client_id/secret, redirect_uri, owner_ids, https_only, trusted_hosts, rate_limit_enabled, session_max_age |
| verification | api_url, api_key, api_timeout, sync_url |
| health | interval_minutes, gateway_timeout_minutes (0 = off; `enabled`/`watchdog_enabled` derived) |
| cogs | per-cog load switch (8 cogs) |
| logging | log_level, log_file, rotate_logs, log_retention_days, loggers |

## Deploy
- `Dockerfile` (multi-stage), `docker-compose.yml`: `bot` (discord-bot:latest) + `db` (postgres:17-alpine);
  volumes bot_data, bot_logs, postgres_data
- Scripts: `run_bot.sh`, `docker-build.sh`, `deploy-changes.sh`; ops in `RUNBOOK.md`
- Health: `GET /health` (web) + in-process HealthChecker / GatewayWatchdog
