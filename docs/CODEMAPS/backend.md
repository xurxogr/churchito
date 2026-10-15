# Backend (Web Dashboard)

<!-- Generated: 2026-10-09 | Files scanned: 220 | Token estimate: ~800 -->

FastAPI + Jinja2 + HTMX. Config only; operational actions belong in a separate web.
`web/app.py:create_app(settings, db_service, bot)` → state: settings, db_service, bot, templates, i18n.

## Middleware (outer → inner)
ContentSizeLimit (413) → ProxyHeaders → Session (`bot_session`, lax) → CSRF (403)
→ RateLimit (429, optional, in-memory) → SecurityHeaders (CSP, X-Frame).
Missing `WEB__SECRET_KEY` + https_only → startup error.

## Routes
```
GET  /health                                    app.py (bot status JSON)
GET  /auth/login | /auth/callback  POST /auth/logout   auth/oauth.py (Discord OAuth2)
GET  /  /login  /dashboard                      routers/dashboard.py
GET  /guild/{gid}                               config.guild_config (cog list, lang from Accept-Language)
GET  /guild/{gid}/cog/{cog}                     config.cog_settings (partials/cog_settings.html)
POST /guild/{gid}/cog/{cog}/toggle              config.toggle_cog → notify_cog_toggled
POST /guild/{gid}/cog/{cog}/option/{key}        config.update_option → notify_cog_config_changed
POST /guild/{gid}/cog/{cog}/options             config.update_options_batch
GET  /guild/{gid}/panels                        panels.list_panels
POST /guild/{gid}/panels/create
GET  /guild/{gid}/panels/{pid}/edit
POST /guild/{gid}/panels/{pid}/update|delete|post|unpost
```

## Access (web/dependencies.py)
`require_auth` (session user) → `require_guild_access`: bot owner | inviter still member |
guild owner | configured admin roles. `get_db_session` yields AsyncSession.

## Option Save Pipeline
```
form str ─► config_forms.convert_form_value (int/JSON/table/embed; ID cols → int,
            ID_COLUMN_TYPES = role, channel, voice_channel, voice_channel_or_category)
         ─► config_validation.prepare_option_value / validate_option_value
            (channel perms, manageable_only roles, custom_validator)
         ─► ConfigService.set_value(s): schema.config_validator over stored ∪ new values when a
            config_validator_keys option is saved (rejects all of them together) → commit
         ─► cog_notifications.notify_cog_config_changed (error ⇒ "Saved, but…")
```
Table `table_ref` columns (`source={option, column}`) render as a select of the source table's values
(`views/cog_settings.resolve_table_refs`; live refresh in the page via `refreshTableRef`).
Game: options shown/validated via `schema.options_for_game` (`game_cogs.game_for_schema`); saving the bot
`game` runs `apply_game_change` (switch off unsupported cogs, notify game-dependent cogs) and the partial
OOB-swaps the whole sidebar (`views/cog_tabs.build_cog_tabs`, `partials/cog_tab.html`). Cogs the game
doesn't support are hidden: left out of the tabs, and every cog route answers 404 (`_visible_schema`).
Panels: `panel_forms.py` parses snowflakes, role mappings, required roles.

## View Builders (web/views/cog_settings.py)
`list_sendable_channels`, `list_voice_channels`, `list_categories`, `list_selectable_roles`, `list_assignable_roles`,
`get_locked_options`, `build_option_data` (translated via i18n), `build_preview_data` (embed preview).
IDs sent to JS as strings (precision).

## Templates / Static
`templates/`: base, login, dashboard, guild_config, error, partials/{cog_settings,panel_edit,panels_list}.html
`static/`: css/style.css, js/escape.js, js/htmx.min.js

## i18n
`i18n/__init__.py:I18nService` (locales en, es) · `schema_translator.py` translates schema names,
descriptions, choices, columns · `default_migrator.py` (only referenced from tests).
