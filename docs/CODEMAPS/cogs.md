# Discord Bot Cogs Codemap

<!-- Generated: 2026-05-17 | Files scanned: 126 | Token estimate: ~1500 -->

**Last Updated:** 2026-05-17
**Entry Point:** `discord_bot/bot.py:_load_cogs()`

## Cog Loading System

```python
# discord_bot/bot.py:_load_cogs()
cogs_to_load = [
    "discord_bot.verification.cog",
    "discord_bot.autoname.cog",
    "discord_bot.purge.cog",
    "discord_bot.stockpile.cog",
    "discord_bot.roles.cog",
]
for cog_module in cogs_to_load:
    await self.load_extension(cog_module)
```

Each cog is a `commands.Cog` subclass that:
1. Handles Discord events (on_member_join, on_message, etc.)
2. Registers commands and application commands
3. Manages persistent views (button interactions)
4. Delegates business logic to Service classes

---

## Verification Cog

**File:** `discord_bot/verification/cog.py`
**Class:** `VerificationCog(commands.Cog)`

### Package layout

The cog keeps the state, the lifecycle hooks, the listeners and thin wrappers;
the logic lives in modules that receive the cog through the
`VerificationCogHandlers` protocol (`cog_protocol.py`):

| Module | Responsibility |
|--------|----------------|
| `screenshot_timer.py` | Restore timers on boot, start/cancel timers, auto-reject on timeout |
| `health.py` | Stale verification cleanup, tracker initialization, periodic panel health check |
| `embed_rebuild.py` | Rebuild pending moderation embeds after a template change |
| `dm_routing.py` | Route DMs to the pending request of their author, no-pending reply |
| `member_events.py` | Cancel on member leave, welcome card on role completion |
| `config_events.py` | Dashboard config changes and cog toggles (panel create/remove) |
| `panel.py` | Verification panel check and creation |
| `handlers/` | Start, DM intake, moderator decisions, mod messages, welcome card |

### Events & Handlers

| Event | Handler | Purpose |
|-------|---------|---------|
| `on_ready` | `cog_load()` | Restore pending verifications, start health check |
| `on_member_join` | `on_member_join()` | Trigger verification flow |
| `on_message` | `on_message()` | Handle screenshot uploads |
| Button click | `on_verification_button()` | Member/Ally selection |
| Button click | `on_mod_review_button()` | Accept/Reject/Re-review |

### Data Models

**Model files:**
- `discord_bot/verification/models/verification_request.py` - ORM model
- `discord_bot/verification/models/api_response.py` - API response schemas

```python
class VerificationRequest(Base):
    __tablename__ = "verification_requests"

    id: int  # autoincrement
    public_id: str(21)  # NanoID, prevents IDOR
    guild_id: int
    user_id: int
    username: str(100)
    verification_type: str(20)  # "REGULAR", "ALLY", etc.

    # Screenshots
    screenshot_1_url: str (nullable)
    screenshot_2_url: str (nullable)

    # OCR results (JSON)
    player_info: dict (nullable)  # {name, level, faction, ...}

    # Review info
    reviewed_by_id: int (nullable)
    reviewed_by_username: str (nullable)
    rejection_reason: str (nullable)
    mod_message_id: int (nullable)

    # Status
    status: str(30)  # PENDING_SCREENSHOTS, SUBMITTED, PENDING_REVIEW, APPROVED, REJECTED

    # Timestamps
    created_at: datetime
    screenshots_submitted_at: datetime (nullable)
    reviewed_at: datetime (nullable)
```

**Indexes:** `ix_verification_guild_id`, `ix_verification_user_id`, `ix_verification_status`

### Verification Processing

**File:** `discord_bot/verification/auto_processor.py`

New functions for per-reason auto-reject toggles:
```python
def process_verification(
    request: VerificationRequest,
    api_response: VerificationAPIResponse,
    config: dict[str, Any],
    member_display_name: str,
) -> set[RejectType]:
    """Check all verification rules, return set of ALL failures."""
    # Returns: {RejectType.WRONG_FACTION, RejectType.TIME_DIFF, ...}

def get_auto_rejectable_failures(
    config: dict[str, Any],
    failures: set[RejectType],
) -> set[RejectType]:
    """Filter failures to only those with auto-reject enabled (per-reason toggles)."""

def is_auto_reject_enabled(config: dict[str, Any], reason: RejectType) -> bool:
    """Check if auto-rejection is enabled for a specific reason."""

def get_auto_reject_config_key(reason: RejectType) -> ConfigKey | None:
    """Get the config key for an auto-reject toggle."""
```

**File:** `discord_bot/verification/enums/reject_type.py`

```python
class RejectType(StrEnum):
    """Types of verification rejection (6 types)."""
    INVALID_SCREENSHOTS = "invalid_screenshots"  # API 422
    WRONG_FACTION = "wrong_faction"
    WRONG_SHARD = "wrong_shard"
    HAS_REGIMENT = "has_regiment"
    NAME_MISMATCH = "name_mismatch"
    TIME_DIFF = "time_diff"
```

### Service

**File:** `discord_bot/verification/service.py`

Key methods:
```python
async def create_request(guild_id: int, user_id: int, username: str, ...) -> VerificationRequest
async def get_request(request_id: int) -> VerificationRequest | None
async def get_pending_by_user(guild_id: int, user_id: int) -> VerificationRequest | None
async def get_all_pending_screenshots() -> list[VerificationRequest]
async def update_screenshots(request_id: int, urls: dict) -> bool
async def update_status(request_id: int, status: str) -> bool
async def approve(request_id: int, reviewed_by_id: int, reviewed_by_username: str) -> bool
async def reject(request_id: int, rejection_reason: str, reviewed_by_id: int) -> bool
```

### Configuration Schema

**File:** `discord_bot/verification/config.py` — `COG_NAME`,
`SCREENSHOT_FALLBACK_TIMEOUT_MINUTES` and `VERIFICATION_CONFIG_SCHEMA`, assembled
from one module per dashboard section in `discord_bot/verification/config_schema/`
(`general`, `panel`, `regular`, `ally`, `mod_panel`, `user_messages`,
`mod_messages`, `api`, `steam`; each exposes an `OPTIONS` list). The welcome
card URL validator lives in `discord_bot/verification/template_url.py` (outside
`handlers/`, so the schema never imports the handlers package).

Config options include:
- `enabled` - Enable/disable verification cog
- `mod_channel_id` - Channel for mod reviews
- `verification_role_id` - Role to assign on approval
- `screenshot_timeout_minutes` - Screenshot submission deadline
- `auto_process_mode` - OCR integration (BOTH, ACCEPT_ONLY, REJECT_ONLY, NONE)
- `name_match_mode` - Match user's in-game name (EXACT, CONTAINS)
- **Per-reason auto-reject toggles** (NEW, v2025-04-24):
  - `auto_reject_invalid_screenshots` - Auto-reject if API returns 422
  - `auto_reject_wrong_faction` - Auto-reject if faction mismatch
  - `auto_reject_wrong_shard` - Auto-reject if shard mismatch
  - `auto_reject_has_regiment` - Auto-reject if user has wrong regiment
  - `auto_reject_name_mismatch` - Auto-reject if name doesn't match
  - `auto_reject_time_diff` - Auto-reject if screenshot too old
- Plus embed customization (titles, colors, descriptions)

### Event Bus

Publishes:
- `VerificationCompleted` - After approval
- `VerificationRejected` - After rejection

### Handlers

**File:** `discord_bot/verification/handlers/`

- `start.py` - Start verification: pre-checks (enabled, mod channel, blocking roles,
  pending requests), create request, DM instructions/Steam request, mod message, tracker
- `mod_action.py` - Moderator decision plumbing: authorize + defer, validate request, publish decision
- `approval.py` - Accept: role changes, approval DM, confirmation
- `rejection.py` - Reject: reason selector, rejection DM, confirmation
- `auto_reject_review.py` - Send an auto-rejected request back to manual review
- `dm_intake.py` - DM with screenshots / Steam URL: store items, ack partial submissions,
  then API + Steam checks and mod notification (`handle_dm_screenshots`)
- `auto_processing.py` - OCR integration (if enabled)
- `mod_messages.py` - Update mod channel messages (preserves existing data)
- `mod_review.py` - Screenshots-received update: auto-approve/reject decision or manual review embed
- `utils.py` - Helper functions

### API Response Models

**File:** `discord_bot/verification/models/api_response.py`

```python
class VerificationAPIResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")  # Strict validation

    name: str              # Player's in-game name
    level: int             # Player's level
    regiment: str          # Regiment name
    faction: str           # Faction.api_value: 'colonial' or 'warden'
    shard: str             # 'ABLE' or 'CHARLIE'
    ingame_time: str       # Time in screenshot (e.g., "267, 21:45")
    war_number: int        # Current war number
    current_ingame_time: str  # Current in-game time (e.g., "268, 14:30")

class VerificationAPIResult(BaseModel):
    model_config = ConfigDict(extra="forbid")  # Strict validation

    success: bool
    status_code: int
    response: VerificationAPIResponse | None
    error_message: str | None
```

### Embed Placeholders

Available placeholders for mod embed templates and status messages:

| Placeholder | Description | Used In |
|-------------|-------------|---------|
| `{username}` | Stored username from request | All templates |
| `{user_mention}` | Discord mention (`<@user_id>`) | All templates |
| `{user_display_name}` | Display name (plain text, fallback to username) | Mod embed (pending) |
| `{verification_type}` | Type display name | All templates |
| `{status}` | Current status text | Mod embed |
| `{created_at}` | Formatted date (YYYY-MM-DD HH:MM) | Mod embed |
| `{created_at_relative}` | Relative timestamp (`<t:UNIX:R>`) | Mod embed |
| `{war}` | War number from OCR | Mod embed |
| `{moderator}` | Moderator username (NEW: 2026-05-13) | Status templates |
| `{moderator_display_name}` | Moderator Discord display name (NEW: 2026-05-13) | Status templates (approved/rejected) |
| `{reason}` | Rejection reason | Status rejected template |

**Note:** `format_message()` converts literal `\n` to actual newlines and passes both `moderator` and `moderator_display_name` for status updates.

---

## Purge (Cleanup) Cog

**File:** `discord_bot/purge/cog.py`
**Class:** `PurgeCog(GuildCommandCog)`

### Commands

```python
/purge_war <hours>     # Start a war end purge (name from WAR_COMMAND_NAME)
/purge_global <hours>  # Start a global purge (name from GLOBAL_COMMAND_NAME)
```

Each command is registered per guild only when its type is fully configured
(`get_available_purge_types`). Moderators then vote through the buttons of
the moderation message (`purge:authorize:<public_id>` / `purge:cancel:<public_id>`)
and members confirm through `purge:confirm:<public_id>`; the cog's
`on_interaction` dispatches them by prefix.

### Package layout

The cog keeps the command registration, the lifecycle hooks, the minute loop,
the button dispatch and the in-memory tracking dictionaries (`_active_purges`,
`_authorized_purges`, `_cancel_pending_purges`, `_pending_deletions`). The
flow lives in modules that receive the cog through the `PurgeCogHandlers`
protocol in `cog_protocol.py`, so none of them imports the cog back:

| Module | Contents |
|--------|----------|
| `guild_config.py` | Pure readers of the config: available types, required reactions, admin roles, display name, config snapshot |
| `creation.py` | `handle_purge` (permission check + per-guild creation lock) and `create_purge` (record, log, self-authorization, moderation message) |
| `moderation.py` | `handle_authorize` / `handle_cancel` under the per-record vote lock; CANCEL_PENDING transition and the cancellation clean-up |
| `confirmation.py` | `handle_confirm`: toggles the member's confirmation and the reaction role (best effort) |
| `messaging.py` | `create_mod_view`, `update_mod_message`, `send_user_message`, `authorize_purge` (status change + execution tracking + announcement) |
| `scheduler.py` | `restore_active_purges` on boot and the loop checks: expirations, CANCEL_PENDING reverts, ready executions, message retention |
| `execution.py`, `phases/`, `plan.py`, `results.py` | The execution engine (below) |

### Data Models

**File:** `discord_bot/purge/models/`

```python
class PurgeRecord(Base):
    __tablename__ = "purge_records"

    id: int (primary key)
    public_id: str(21)  # NanoID, prevents IDOR
    guild_id: int
    purge_type: str(50)  # "war", "global", etc.
    status: str(50)      # PENDING, AUTHORIZED, EXECUTED, CANCELLED

    # Initiator
    initiated_by: int

    # Message IDs (for tracking Discord messages)
    mod_channel_id, mod_message_id
    user_channel_id, user_message_id

    # Vote tracking (JSON arrays of user IDs)
    authorized_by: list[int]
    cancelled_by: list[int]
    confirmed_by: list[int]

    # Snapshot & results (JSON)
    config_snapshot: dict
    execution_result: dict (nullable)

    # Timestamps
    created_at, scheduled_for, authorized_at
    executed_at, expires_at

    # Relationship
    user_results: list[PurgeUserResult]
```

```python
class PurgeUserResult(Base):
    __tablename__ = "purge_user_results"

    id: int
    purge_id: int (FK -> PurgeRecord)
    user_id: int
    action: str  # "removed", "warned", "skipped"
    reason: str (nullable)
```

**Indexes:** `ix_purge_guild_id`, `ix_purge_status`, `ix_purge_created_at`

### State Machine

```
PENDING → AUTHORIZED → EXECUTED / CANCELLED
          (after mod votes)   (or manual cancel)
```

### Execution Engine

**File:** `discord_bot/purge/execution.py`

```python
async def execute_purge(cog: PurgeCog, guild_id: int, purge_id: int) -> None:
    """Load the authorized record, run the phases, finalize and publish."""
```

`execute_purge` orchestrates small helpers: `_log_start` → `_run_phases`
(cleaning, promotions, global removal, reaction-role cleanup; always
followed by `results.flush()`) → `_finalize_purge_record` → `_publish_outcome`.

**Package:** `discord_bot/purge/phases/` — the phases themselves. The
package `__init__` re-exports the public API used by `execution.py`:

- `context.py` — `make_execution_log` (bounded deque), `PhaseContext` and the
  audit helpers `append_log` / `update_progress`.
- `roles.py` — role helpers shared by cleaning and promotion
  (`member_role_ids`, `replacement_roles`, `set_member_roles`, `refreshed_member`).
- `cleaning.py` — `apply_cleaning_to_member`, `execute_cleaning_phase` /
  `execute_global_cleaning_phase` (non-confirmed users).
- `promotion.py` — `build_promotion_map`, `execute_promotion_phase` (role
  promotions → default promotion).
- `removal.py` — `execute_global_removal_phase`.

**File:** `discord_bot/purge/plan.py` — `PurgePlan.from_record(record)` (typed,
frozen view of the config snapshot), `PurgeStats` (phase counters →
`to_execution_result`) and `build_finish_message(config, plan, stats)`.

### Configuration

Includes options for vote requirements, expiration hours, notification channels.

---

## Stockpile Cog

**File:** `discord_bot/stockpile/cog.py`
**Class:** `StockpileCog(GuildCommandCog)`

### Commands

```python
/stockpile_add <hex> <city> <stockpile_name> <code> <role1> [role2] [role3]  # Add stockpile
/stockpile_show [hex] [city]                                                  # List stockpiles
/stockpile_delete <hex> <city> <stockpile_name>                               # Remove stockpile
/stockpile_edit <stockpile_name> <code> [hex] [city]                          # Change the code
```

Command names come from the guild configuration (see `STOCKPILE_COMMANDS`).

### Package layout

The cog only keeps the per-guild command registration, the lifecycle hooks
and the shared state (creation/pinned locks, the autocomplete name-row cache);
everything else receives the cog through the `StockpileCogHandlers` protocol
in `cog_protocol.py`, so the handler modules never import the cog back:

| Module | Contents |
|--------|----------|
| `handlers/common.py` | `authorize_command` (enabled, channel, role checks every command starts with), `format_stored_stockpile_message` (delete/edit success text) |
| `handlers/add.py`, `show.py`, `delete.py`, `edit.py` | One `handle_stockpile_*` per command; the cog's `_handle_stockpile_*` methods delegate to them |
| `autocomplete.py` | Hex/city choices from `load_hex_cities()`, role choices from `ALLOWED_VIEW_ROLES`, name choices from the cached name rows (`get_name_rows`) |
| `notifications.py` | `send_add/delete/edit_notification`: configured embed posted to the command channel |
| `pinned.py` | `update_pinned_message` / `delete_pinned_message`: the board listing every stockpile, reposted and stored in config (`PINNED_MESSAGE_ID`/`PINNED_CHANNEL_ID`) |

### Data Models

**File:** `discord_bot/stockpile/models/stockpile.py`

```python
class Stockpile(Base):
    __tablename__ = "stockpiles"

    id: int (primary key)
    public_id: str(21)  # NanoID, prevents IDOR
    guild_id: int
    hex_key: str(50)    # Map location ID
    city: str(100)      # City name
    name: str(10)       # Stockpile name (e.g., "A", "B")
    code: str(6)        # Access code
    view_roles: list[int]  # JSON array of role IDs
    created_by: int
    created_at: datetime
```

**Indexes:** `ix_stockpile_guild_id`, `ix_stockpile_hex_city`

### Service

**File:** `discord_bot/stockpile/service.py`

```python
async def create_stockpile(...) -> Stockpile
async def get_stockpile(stockpile_id: int) -> Stockpile | None
async def get_all_by_guild(guild_id: int) -> list[Stockpile]
async def get_visible_by_guild(guild_id: int, user_role_ids: list[int]) -> list[Stockpile]
async def delete_stockpile(stockpile_id: int) -> bool
```

### Configuration Schema

**File:** `discord_bot/stockpile/config.py`

Organized into sections:
- **General:** Command channel, command names (add/show/delete/edit). Names are
  validated with `common/utils/command_name.py` (Discord's lowercase/`[-_\w]`/1-32
  rule, NFC-normalized) both at save time (`custom_validator`) and at
  registration (`choose_command_name` falls back to the default name — and logs —
  when the stored name is invalid or already used by another command in the
  guild; if the default is taken too it returns None and the guild's commands
  are left untouched). Purge's `WAR/GLOBAL_COMMAND_NAME` and the roles cog's
  `COMMAND_PREFIX` use the same helpers, and the three cogs' `on_ready` only
  sync guilds whose registration succeeded (a sync after a failure would push a
  partial tree and wipe the guild's commands).
- **Display:** Embed title, description, color, field formatting
- **Notifications:** Show all stockpiles on change, notification channel

---

## Roles Cog

**File:** `discord_bot/roles/cog.py`
**Class:** `RolesCog(GuildCommandCog)`

### Commands

```python
/{prefix} create <name> <channel> <type>  # Create a new panel
/{prefix} add_role <panel> <emoji> <role>  # Add emoji-role mapping
/{prefix} remove_role <panel> <emoji>       # Remove mapping
/{prefix} post <panel>                       # Post panel to channel
/{prefix} refresh <panel>                    # Update posted panel
/{prefix} delete <panel>                     # Delete panel
/{prefix} list                               # List all panels
/{prefix} info <panel>                       # Show panel details
```

### Panel Types

| Type | Behavior |
|------|----------|
| `toggle` | React = add role, unreact = remove role |
| `exclusive` | Only one role allowed, switching removes previous |
| `verify` | One-time selection, reaction removed after role assignment |

### Package layout

The cog keeps the per-guild command registration, the listeners, the
per-user locks and the cache of posted panel messages. The work lives in
modules that receive the cog through the `RolesCogHandlers` protocol in
`cog_protocol.py`, so none of them imports the cog back:

| Module | Contents |
|--------|----------|
| `reactions.py` | Reaction hot path: `handle_reaction` (enabled + panel-message caches, user lock), `process_reaction`, `handle_toggle` / `handle_exclusive` / `handle_verify`, `remove_user_reaction` |
| `notifications.py` | Audit channel + DM notifications: `send_audit_message`, `send_configured_audit`, `send_panel_edited_audit`, `on_role_added` / `on_role_removed`, `send_missing_role_dm` |
| `emoji.py` | `parse_emoji` (`<:name:id>` or unicode), `mapping_to_partial_emoji`, `find_mapping_emoji` |
| `access.py` | `require_manager`: the permission preamble shared by the management commands |
| `autocomplete.py` | `panel_autocomplete` for the panel name option |
| `handlers/panels.py` | `handle_create`, `handle_delete`, `handle_list`, `handle_info` |
| `handlers/mappings.py` | `handle_add_role`, `handle_remove_role` |
| `handlers/posting.py` | `handle_post`, `handle_refresh` (a deleted message unposts the panel) |

The cog keeps thin `_handle_*` / `_on_role_*` wrappers that delegate to
these modules, so tests and the dashboard keep a single entry point.

### Data Models

**File:** `discord_bot/roles/models/reaction_panel.py`

```python
class ReactionPanel(Base):
    __tablename__ = "reaction_panels"

    id: int (primary key)
    public_id: str(21)        # NanoID, prevents IDOR
    guild_id: int
    channel_id: int
    message_id: int | None    # Set after posting
    name: str(100)
    panel_type: str(20)       # toggle, exclusive, verify

    role_mappings: list[dict] # [{emoji, emoji_id, role_id, display_name}]
    required_roles: list[int] # Role IDs required to use panel

    dm_on_missing_role: bool
    dm_on_role_change: bool
    embed_config: dict | None

    created_by: int
    created_at: datetime
```

**Indexes:** `ix_reaction_panel_guild_id`, `ix_reaction_panel_message`

### Service

**File:** `discord_bot/roles/service.py`

```python
async def create_panel(...) -> ReactionPanel
async def get_by_id(panel_id: int) -> ReactionPanel | None
async def get_by_message_id(guild_id, channel_id, message_id) -> ReactionPanel | None
async def get_all_for_guild(guild_id: int) -> list[ReactionPanel]
async def add_mapping(...) -> ReactionPanel | None
async def remove_mapping(...) -> ReactionPanel | None
async def delete(panel_id: int) -> bool
```

### Event Handlers

| Event | Handler | Purpose |
|-------|---------|---------|
| `on_raw_reaction_add` | `_handle_reaction()` | Add role on reaction |
| `on_raw_reaction_remove` | `_handle_reaction()` | Remove role on unreaction |

**User Lock Manager:** Prevents race conditions when same user clicks multiple reactions quickly.

### Configuration Schema

**File:** `discord_bot/roles/config.py`

Organized into groups:
- **General:** Command prefix (default: "roles")
- **Permissions:** Manage roles permission
- **Audit:** Audit channel, notification switches
- **Audit Messages:** Templates for panel/role change notifications
- **User DM Messages:** Missing role, role added/removed templates
- **Display:** Default panel embed template
- **Error Messages:** No permission, not found, missing required role

---

## AutoName Cog

**File:** `discord_bot/autoname/cog.py`
**Class:** `AutoNameCog(commands.Cog)`

### Events

| Event | Handler | Purpose |
|-------|---------|---------|
| `on_member_join` | `on_member_join()` | Auto-rename new members |
| `on_member_update` | `on_member_update()` | Rename if nick changes |

### Service

**File:** `discord_bot/autoname/service.py`

```python
async def apply_naming_rule(member: discord.Member, guild_id: int) -> bool:
    """Apply naming rule to a member based on guild config."""
```

### Configuration

Inherits from `Guild.prefix` model + guild config:
```python
ConfigOption(key="enabled", ...)
ConfigOption(key="name_format", ...)  # Template string
ConfigOption(key="name_match_mode", ...)  # Exact/Contains
```

### Full-guild syncs from the dashboard

AutoName and Derived Roles iterate every member (nickname / role edits, one
REST call each) in `_sync_guild`. When the dashboard triggers one via
`on_config_changed` / `on_cog_toggled`, the cog runs it through
`BackgroundTasks` (`discord_bot/common/utils/background_tasks.py`) so the web
request returns immediately; failures are logged by the task helper and
`cog_unload` cancels in-flight syncs. Verification uses the same helper for
the immediate auto-rejections spawned while restoring pending requests. `_sync_guild` skips a guild whose sync
is already running (`_syncing_guilds`), so the periodic loop and a dashboard
change never run two passes over the same members at once.

### Slash command syncs

Stockpile, Roles and Purge share the per-guild command lifecycle through the
`GuildCommandCog` base (`discord_bot/common/cogs/guild_command_cog.py`): the
`CogConfigCache`-backed `_is_cog_enabled` / `_get_config` helpers, the
`_registered_commands` registry, `_unregister_guild_commands`,
`_sync_guild_commands`, `recover_guild_commands`, `_start`, `cog_load` /
`cog_unload`, the `on_ready` / `on_guild_join` / `on_guild_remove` listeners
and the dashboard callbacks `on_cog_toggled` / `on_config_changed` (driven by
the `command_registration_keys` class attribute). Each cog implements only
`_register_guild_commands` and overrides the hooks it extends (Purge's
expiration loop, Stockpile's pinned message, each cog's extra caches on
`on_guild_remove`), calling `super()`.

They push their per-guild command tree through
`sync_guild_commands` (`discord_bot/common/utils/command_sync.py`), which
logs the outcome and raises `CommandSyncError` when Discord rejects the sync
(e.g. `403 Missing Access`). Startup paths (`on_ready`, `on_guild_join`)
suppress the error so one guild cannot stop the others; dashboard callbacks
(`on_config_changed`, `on_cog_toggled`) let it propagate so the config page
shows the "Saved, but the bot could not apply the change" message. All three
cogs re-register and sync inline in `on_config_changed`: the dashboard saves
every changed option in a single request, so no debouncing is needed.

Registration lives in `_start()`, called from `on_ready` at startup and from
`cog_load` when the bot is already ready (the health checker reloading a
missing extension; the dashboard no longer offers a reload button). `cog_unload`
removes the instance's tracked commands from the tree first: discord.py only
ejects decorator-defined commands, so without it a reloaded cog would find every
name taken and the old instance would keep serving the commands. `_start()`
only syncs guilds whose tracked commands changed during registration: READY
fires again on every gateway reconnect, and re-pushing an unchanged tree for
each guild would only burn Discord's command rate limits. Purge's `_start()`
also restores active purges and starts the expiration loop.

---

## Shared Cog Infrastructure

### Base Cog Methods

All cogs expose (the dashboard reads it):
```python
def get_locked_options(self) -> dict[str, dict]:
    """Return options that are locked by deployment config."""
```

Cogs with per-guild slash commands (Purge, Roles, Stockpile) extend
`GuildCommandCog` (`discord_bot/common/cogs/`), which provides that default
plus the command registry, cache-backed config helpers, lifecycle hooks and
`recover_guild_commands` (used by the bot on `CommandNotFound` and by the
health checker). See "Slash command syncs" above.

### View Persistence

Views registered in `cog_load()` for button interactions:

```python
async def cog_load(self):
    self.bot.add_view(VerificationPanelView())
    self.bot.add_view(ModReviewView())
```

Views persist across bot restarts (no timeout).

### Configuration Loading

```python
async def cog_load(self):
    async with self.bot.database.session() as session:
        config_service = ConfigService(session)
        config = await config_service.get_all_config(
            guild_id=guild_id,
            cog_name=self.COG_NAME
        )
```

### Health Checks

Cogs can implement periodic health checks:

```python
@tasks.loop(minutes=1)
async def health_check_loop(self):
    """Periodic validation of cog state."""
```

Loops with a per-guild configurable interval (verification health check,
autoname/derived roles sync) keep a `GuildScheduler`
(`discord_bot/common/utils/guild_scheduler.py`): each tick only reads the
configuration of guilds that are due, and `on_config_changed` /
`on_cog_toggled` call `reset(guild_id)` so a new interval applies on the
next tick.

---

## Cog Registration & Schema

### Config Schema Service

**File:** `discord_bot/common/services/config_schema_service.py`

```python
# During bot.setup_hook():
get_config_schema_service().register_schema(VERIFICATION_CONFIG_SCHEMA)
get_config_schema_service().register_schema(PURGE_CONFIG_SCHEMA)
get_config_schema_service().register_schema(STOCKPILE_CONFIG_SCHEMA)
get_config_schema_service().register_schema(ROLES_CONFIG_SCHEMA)
get_config_schema_service().register_schema(AUTONAME_CONFIG_SCHEMA)
```

This enables:
1. Web UI auto-generation (form fields based on schema)
2. Config validation (when saving)
3. Default value lookup

---

## Error Handling in Cogs

All event handlers wrapped with error catching:

```python
@commands.Cog.listener()
async def on_member_join(self, member: discord.Member):
    try:
        # Event logic
    except Exception as e:
        logger.exception(f"[{guild.name}] Error in on_member_join: {e}")
        # Continue - don't crash bot
```

---

## Testing

**Location:** `tests/` (pytest)

Each cog can be tested in isolation:
- Mock bot, database, discord objects
- Call cog methods directly
- Verify database state and discord API calls

Example coverage targets:
- Verification: State transitions, screenshot validation, OCR integration
- Purge: Vote counting, execution logic
- Stockpile: Role-based visibility, CRUD operations
- AutoName: Name formatting rules
