# Cogs

<!-- Generated: 2026-10-09 | Files scanned: 220 | Token estimate: ~1000 -->

Configurable command names → `config default`. All cogs: `cog.py`, `config.py` (schema), `on_guild_remove`, `on_cog_toggled`, `on_config_changed`.

## verification/ (~50 files)
Flow: panel button → `handlers/start.py` (request + DM) → user DMs screenshots / Steam URL
(`handlers/dm_intake.py`, `on_message`) → `api_client.call_verification_api` (OCR) →
`auto_processor.py` + `handlers/auto_processing.py` (mode: none/reject_only/approve_only/both)
→ mod message (`handlers/mod_review.py`) → `approval.py` | `rejection.py` | `auto_reject_review.py`.
- Status: pending_screenshots → pending_review → approved | rejected | cancelled; type: regular | ally
- RejectType: invalid_screenshots, wrong_faction, wrong_shard, has_regiment, name_mismatch, time_diff, steam_private
- Listeners: on_message, on_interaction, on_member_update (`handlers/welcome_card.py`), on_member_remove
- Loop: `health_check_loop` (1 min, checks in `health.py`); timers: `screenshot_timer.py`
- Wars: `war_sync.py` POSTs API sync URL; `war_state.py` toggles `verification_enabled` when `follow_war_state`
- Config split in `config_schema/` (general, panel, regular, ally, api, steam, mod_panel, mod_messages, user_messages)
- Game (`screenshots.py`): Foxhole 2 screenshots + OCR; Anvil 1 screenshot, no OCR → pending_review (manual).
  Texts use `{screenshot_count}`. Faction choices follow the game; shard options and `{shard*}` placeholders Foxhole only

## purge/
Commands: `/purge_war`, `/purge_global` (names configurable).
`creation.py` → mod message, votes in `moderation.py` (authorize/cancel) → `scheduler.py` (1-min loop:
restore, expire, execute, retention) → `execution.py` → `phases/` cleaning · promotion · removal · roles
→ `results.py` (buffered `purge_user_results`). Member "I stay" button: `confirmation.py`.
Status: pending → authorized → executed | failed; expired; cancel_pending → cancelled. Type: war_end | global.

## stockpile/
Foxhole only. Commands: `/stockpile_add|show|delete|edit` (configurable), hex/city/name autocomplete (`autocomplete.py`, `common/utils/game_data.py`).
`handlers/{add,show,delete,edit}.py` → `service.py`; `pinned.py` keeps one listing message; `notifications.py` posts changes.
Listener: on_guild_role_delete (prunes view_roles).

## roles/
Group `/roles` (configurable): create, add_role, remove_role, post, refresh, delete, list, info.
Panel types: toggle | exclusive | verify. Hot path `reactions.py` (on_raw_reaction_add/remove).
Panels also managed from web (`web/routers/panels.py`). Audit/DMs: `notifications.py`.

## derived_roles/
Rules table: trigger role → `implies` | `requires` | `incompatible` → target role.
`exclusive_groups` table (group name + role): one role per group kept — granted by a rule > just gained
(event) > first listed; a role dropped by a group is not re-added in the same evaluation.
`engine.compute_role_changes` (pure, cascades ≤ MAX_PASSES=10); `validator.find_rule_conflicts` /
`validate_exclusive_groups` on save.
on_member_update applies rules; `sync_loop` + `GuildScheduler` reconciles every `sync_interval`; audit channel messages.

## autoname/
on_member_update + 1-min loop for full-guild syncs; `service.py` pure nickname calculation from role prefixes.

## wars/ (GuildCommandCog)
Group `/war` (configurable, default `war`): `start <number> <faction> [date]`, `end <winner> [date]`, `status`.
Faction/winner choices = the guild's game factions (`_add_start_command(group, game)`; re-registered on game change).
`War.faction` is the faction played that war, independent of verification's required faction.
Gate: configured roles (`handlers/common.authorize_command`). `service.py:WarService` start_war/end_war/get_active_war.
Rules: one active war per guild, number must increase, dates not in future, end ≥ start (`exceptions.py`).
Emits WAR_STARTED/WAR_ENDED (`events.py`); announcements via `notifications.py` + templates in config.
War status/result derived on the model (pending/active/ended, victory/defeat/unknown).

## activity/
Counts voice time per member and tag during the active war. Tags are defined in a `tags` table
(cumulative | ladder); channels, categories and role rules pick one (`table_ref` column).
```
on_voice_state_update / on_presence_update → tracking.placement_for(voice, tags, count_muted, activities, required_game)
  → _apply_placement: tracking.session_changes → one open VoiceSession per tag, register WarParticipant
on_message (tracked_text_channels, threads → parent) → text.tags_due (5-min cooldown per member+tag,
  skipped while counting the tag in voice) → TextCredit of 5 min, register WarParticipant
flush_loop (15 min) → flush_open_sessions → _apply_role_rules
  (per tag: roles.role_targets → role_sync.grant_role, then revoke_role for ladder lower steps)
WAR_STARTED → take roles back (role_removal=war_start) → _resync_guild
WAR_ENDED   → close_open_sessions → take back (war_end) else final grant
```
- Deafened never counts; muted counts unless `count_muted=false`; a member visibly playing a game other than
  the guild's counts only with `count_other_games=true` (needs `bot.presences_intent`, else the option is locked)
- Config: tags (tag, mode), tracked_channels (voice_channel_or_category + tag; repeat a row per tag; a channel
  counts under its own tags plus its category's; moving a channel between categories resyncs),
  tracked_text_channels (text channel + tag), count_muted,
  count_other_games, role_rules (tag, min_hours, role), role_removal (global: never|war_end|war_start)
- `validation.validate_tag_references` is the schema's `config_validator`: tags used must be defined; a ladder
  needs distinct step hours and roles no other tag grants
- Per-guild `KeyedLocks`; startup `close_stale_sessions` + resync

## Shared
`common/cogs/guild_command_cog.py` (per-guild slash commands) · `common/services/embed_builder.py`
(placeholders, embed sections, `build_embed*`) · `common/utils/command_name.py` (validate/resolve names).
