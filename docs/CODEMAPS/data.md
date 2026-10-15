# Data

<!-- Generated: 2026-10-09 | Files scanned: 220 | Token estimate: ~950 -->

SQLAlchemy 2.0 async (`common/models/base.py:Base`). SQLite (aiosqlite, default; WAL, foreign_keys=ON) or PostgreSQL (asyncpg).
All datetimes `DateTime(timezone=True)` UTC. Discord IDs `BigInteger`. Public IDs: nanoid `public_id`.

## Tables
```
guilds                 id PK(discord) name prefix language(5) invited_by_id created_at updated_at
guild_configs          id guild_id cog_name key value(JSON) updated_at   UQ(guild_id,cog_name,key)
guild_cogs_enabled     id guild_id cog_name enabled                     UQ(guild_id,cog_name)

verification_requests  id public_id guild_id user_id username verification_type status
                       screenshot_1_url screenshot_2_url steam_profile_url player_info(JSON)
                       reviewed_by_id reviewed_by_username rejection_reason mod_message_id
                       created_at screenshots_submitted_at reviewed_at
                       IX(guild_id,user_id) IX(guild_id,status) IX(user_id) IX(status)

purge_records          id public_id guild_id purge_type status initiated_by
                       mod_/user_ channel_id+message_id authorized_by cancelled_by confirmed_by (JSON int lists)
                       config_snapshot(JSON) execution_result(JSON)
                       created_at scheduled_for authorized_at executed_at expires_at
                       IX(guild_id) IX(status) IX(created_at)
purge_user_results     id purge_id→purge_records CASCADE user_id action_type in_affected_group
                       roles_before roles_after(JSON)          IX(purge_id) IX(user_id)

stockpiles             id public_id guild_id hex_key city name(10) code(6) view_roles(JSON) created_by created_at
                       IX(guild_id,hex_key,city) UQ(guild_id,hex_key,city,name)

reaction_panels        id public_id guild_id channel_id message_id? name panel_type
                       role_mappings(JSON) required_roles(JSON) dm_on_missing_role dm_on_role_change
                       exclusive_require_existing embed_config(JSON) created_by created_at
                       IX(guild_id) IX(guild_id,channel_id,message_id)

wars                   id guild_id name number? faction? winner_faction? started_by started_at ended_by? ended_at?
                       IX(guild_id,ended_at) IX(guild_id,started_at)
war_participants       id war_id→wars CASCADE user_id joined_at       UQ(war_id,user_id) IX(war_id)
voice_sessions         id war_id→wars CASCADE user_id tag(50) channel_id channel_name(100)
                       started_at ended_at? duration_minutes          IX(war_id,user_id) IX(war_id,ended_at)
text_credits           id war_id→wars CASCADE user_id tag(50) channel_id credited_at minutes
                                                                      IX(war_id,user_id)
```

## Relationships
```
wars 1─* war_participants      wars 1─* voice_sessions      wars 1─* text_credits
purge_records 1─* purge_user_results
guilds ··· guild_id (logical, no FK) on every other table
```
Active war = `ended_at IS NULL` (one per guild, enforced in `WarService`).
Open voice session = `ended_at IS NULL`; `duration_minutes` updated by the 15-min flush.

## Services → Tables
ConfigService → guild_configs, guild_cogs_enabled · VerificationService → verification_requests ·
PurgeService → purge_* · StockpileService → stockpiles · ReactionRolesService → reaction_panels ·
WarService → wars · ActivityService → war_participants, voice_sessions, text_credits
(`minutes_by_user(war_id, tag?)` = voice + text).

## Migrations (Alembic, `migrations/versions/`, linear, 28 revisions)
Applied at bot startup (`bot._create_tables` → `upgrade head`). `migrations/env.py` imports every model.
Latest:
```
k5l6m7n8o9p0  rework_verification_and_config_indexes
l6m7n8o9p0q1  drop_redundant_stockpile_indexes
759fbd11fc4b  add_wars_table
8a1c2d3e4f5b  add_activity_tables
m7n8o9p0q1r2  define_activity_tags  (data: tags in use → tags table, untagged rules → "all")
n8o9p0q1r2s3  add_text_credits_table  (head)
```
New model ⇒ add import in `migrations/env.py` + new revision with `down_revision` = current head.
