"""Router for server configuration."""

import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, NamedTuple

from fastapi import APIRouter, Depends, Form, HTTPException, Path, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from discord_bot.common.enums.config_option_type import ConfigOptionType
from discord_bot.common.services.config_schema_service import get_config_schema_service
from discord_bot.common.services.config_service import ConfigService
from discord_bot.common.services.embed_builder import COLOR_TAGS, GLOBAL_PLACEHOLDERS
from discord_bot.i18n import get_i18n_service
from discord_bot.web.cog_notifications import notify_cog_config_changed, notify_cog_toggled
from discord_bot.web.config_validation import prepare_option_value
from discord_bot.web.dependencies import (
    DbSession,
    RequireAuth,
    require_guild_access,
)
from discord_bot.web.game_cogs import (
    apply_game_change,
    cog_toggle_locks,
    game_block_message,
    game_for_schema,
    is_blocked_by_game,
)
from discord_bot.web.middleware import get_csrf_token
from discord_bot.web.views.cog_settings import (
    build_option_data,
    build_preview_data,
    get_locked_options,
    list_assignable_roles,
    list_categories,
    list_selectable_roles,
    list_sendable_channels,
    list_voice_channels,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/guild", tags=["config"])

NOT_FOR_GAME = "not available for the guild's game"


def get_templates(request: Request) -> Jinja2Templates:
    """Get the template engine.

    Args:
        request (Request): FastAPI request

    Returns:
        Jinja2Templates: Configured template engine
    """
    templates: Jinja2Templates = request.app.state.templates
    return templates


def get_browser_language(request: Request) -> str:
    """Get the language from the browser's Accept-Language header.

    Args:
        request: FastAPI request

    Returns:
        str: Language code ('en' or 'es', defaults to 'en')
    """
    i18n = get_i18n_service()
    accept_language = request.headers.get("Accept-Language", "")

    # Parse Accept-Language header (e.g., "es-ES,es;q=0.9,en;q=0.8")
    for part in accept_language.split(","):
        # Extract language code (before any ';' for quality factor)
        lang_part = part.split(";")[0].strip()
        # Get base language (e.g., "es" from "es-ES")
        base_lang = lang_part.split("-")[0].lower()

        if base_lang in i18n.SUPPORTED_LANGUAGES:
            return base_lang

    return i18n.DEFAULT_LANGUAGE


def base_context(request: Request, lang: str | None = None) -> dict[str, Any]:
    """Base context for all templates.

    Args:
        request (Request): FastAPI request
        lang (str | None): Language code (uses default if not provided)

    Returns:
        dict[str, Any]: Context with common variables
    """
    bot = request.app.state.bot
    bot_name = bot.user.name if bot and bot.user else None
    i18n = get_i18n_service()
    return {
        "root_path": request.scope.get("root_path", ""),
        "csrf_token": get_csrf_token(request),
        "bot_name": bot_name,
        "lang": lang or i18n.DEFAULT_LANGUAGE,
    }


async def guild_access_dep(
    request: Request,
    guild_id: Annotated[int, Path()],
    user: RequireAuth,
) -> dict[str, Any]:
    """Dependency to verify guild access.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        user (RequireAuth): Authenticated user

    Returns:
        dict[str, Any]: User data if they have access
    """
    return await require_guild_access(request, guild_id, user)


GuildAccess = Annotated[dict[str, Any], Depends(guild_access_dep)]


def _get_guild_info(bot: Any, guild_id: int) -> dict[str, Any]:
    """Get guild information from the bot.

    Args:
        bot: Bot instance
        guild_id (int): Guild ID

    Returns:
        dict[str, Any]: Guild information
    """
    if bot:
        discord_guild = bot.get_guild(guild_id)
        if discord_guild:
            return {
                "id": str(discord_guild.id),
                "name": discord_guild.name,
                "icon": str(discord_guild.icon.key) if discord_guild.icon else None,
            }
    return {"id": str(guild_id), "name": f"Server {guild_id}"}


@router.get("/{guild_id}", response_class=HTMLResponse)
async def guild_config(
    request: Request,
    guild_id: int,
    user: GuildAccess,
    session: DbSession,
) -> HTMLResponse:
    """Server configuration page.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        user (GuildAccess): User with verified access
        session (DbSession): Database session

    Returns:
        HTMLResponse: Configuration page
    """
    # Verify bot is in this guild
    bot = request.app.state.bot
    if not bot or not bot.get_guild(guild_id):
        raise HTTPException(
            status_code=404,
            detail="You don't have permission to manage this server",
        )

    # Get language from browser
    lang = get_browser_language(request)
    i18n = get_i18n_service()

    schema_service = get_config_schema_service()
    config_service = ConfigService(session)

    schemas = schema_service.get_all_schemas()
    enabled_cogs = await config_service.get_enabled_cogs(guild_id)

    cogs_data = []
    # Sort cogs: "bot" first, then alphabetically by display_name

    def cog_sort_key(item: tuple[str, Any]) -> tuple[int, str]:
        cog_name, schema = item
        # "bot" gets priority 0, everything else gets 1
        priority = 0 if cog_name == "bot" else 1
        # Get translated display name for sorting
        translated_name = i18n.translate(f"cogs.{cog_name}.display_name", lang)
        if translated_name == f"cogs.{cog_name}.display_name":
            translated_name = schema.display_name
        return (priority, translated_name)

    for cog_name, schema in sorted(schemas.items(), key=cog_sort_key):
        is_enabled = enabled_cogs.get(cog_name, False)
        # Get translated display name and description
        translated_display_name = i18n.translate(f"cogs.{cog_name}.display_name", lang)
        translated_description = i18n.translate(f"cogs.{cog_name}.description", lang)
        # Fallback to original if translation is the key itself
        if translated_display_name == f"cogs.{cog_name}.display_name":
            translated_display_name = schema.display_name
        if translated_description == f"cogs.{cog_name}.description":
            translated_description = schema.description

        cogs_data.append(
            {
                "name": cog_name,
                "display_name": translated_display_name,
                "description": translated_description,
                "icon": schema.icon or "⚙️",
                "enabled": is_enabled,
                "toggleable": schema.toggleable,
                "options_count": len(schema.options),
            }
        )

    guild_info = _get_guild_info(request.app.state.bot, guild_id)
    templates = get_templates(request)

    return templates.TemplateResponse(
        request=request,
        name="guild_config.html",
        context={
            **base_context(request, lang),
            "user": user,
            "guild": guild_info,
            "guild_id": guild_id,
            "cogs": cogs_data,
        },
    )


class GuildContext(NamedTuple):
    """Discord guild plus the dropdown sources and locked options for the settings page."""

    guild: Any
    channels: list[dict[str, Any]]
    voice_channels: list[dict[str, Any]]
    categories: list[dict[str, Any]]
    roles: list[dict[str, Any]]
    assignable_roles: list[dict[str, Any]]
    locked_options: dict[str, dict[str, Any]]


def _guild_context(bot: Any, guild_id: int, cog_name: str) -> GuildContext:
    """Resolve the Discord guild plus the dropdown sources and locked options.

    ``roles`` lists every role (for pickers that only check membership) while
    ``assignable_roles`` keeps only those below the bot's top role (for pickers
    whose roles the bot assigns or removes).

    Args:
        bot (Any): Bot instance (may be None when running without the bot)
        guild_id (int): Guild ID
        cog_name (str): Cog name

    Returns:
        GuildContext: Guild (or None), sendable channels, voice channels, categories, all roles,
            assignable roles and locked options
    """
    if not bot:
        return GuildContext(
            guild=None,
            channels=[],
            voice_channels=[],
            categories=[],
            roles=[],
            assignable_roles=[],
            locked_options={},
        )
    discord_guild = bot.get_guild(guild_id)
    channels: list[dict[str, Any]] = []
    voice_channels: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []
    roles: list[dict[str, Any]] = []
    assignable_roles: list[dict[str, Any]] = []
    if discord_guild:
        bot_member = discord_guild.get_member(bot.user.id)
        channels = list_sendable_channels(guild=discord_guild, bot_member=bot_member)
        voice_channels = list_voice_channels(guild=discord_guild)
        categories = list_categories(guild=discord_guild)
        roles = list_selectable_roles(guild=discord_guild)
        assignable_roles = list_assignable_roles(guild=discord_guild)
    return GuildContext(
        guild=discord_guild,
        channels=channels,
        voice_channels=voice_channels,
        categories=categories,
        roles=roles,
        assignable_roles=assignable_roles,
        locked_options=get_locked_options(bot=bot, cog_name=cog_name),
    )


def _resolve_member(discord_guild: Any, user: dict[str, Any] | None) -> Any:
    """Look up the dashboard user's guild member for the placeholder preview.

    Args:
        discord_guild (Any): Discord guild (or None)
        user (dict[str, Any] | None): Authenticated user

    Returns:
        Any: Guild member, or None when unavailable
    """
    if not discord_guild or not user:
        return None
    user_id = user.get("id")
    return discord_guild.get_member(int(user_id)) if user_id else None


async def _render_cog_settings(
    request: Request,
    guild_id: int,
    cog_name: str,
    session: Any,
    user: dict[str, Any] | None = None,
    error: str | None = None,
    lang: str | None = None,
    game_disabled_cogs: list[str] | None = None,
) -> HTMLResponse:
    """Render the cog configuration partial.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        session (Any): Database session
        user (dict[str, Any] | None): Authenticated user (for placeholder preview)
        error (str | None): Optional error message
        lang (str | None): Language code
        game_disabled_cogs (list[str] | None): Cogs a game change just switched off,
            so their sidebar tabs are refreshed

    Returns:
        HTMLResponse: Partial HTML with cog configuration

    Raises:
        HTTPException: 404 when the cog has no configuration schema
    """
    if lang is None:
        lang = get_browser_language(request)

    schema = get_config_schema_service().get_schema(cog_name)
    if not schema:
        raise HTTPException(status_code=404, detail="Cog not found")

    config_service = ConfigService(session)
    config_values = await config_service.get_all_config(guild_id, cog_name)
    is_enabled = await config_service.is_cog_enabled(guild_id, cog_name)
    game = await game_for_schema(config_service=config_service, guild_id=guild_id, schema=schema)
    game_blocked = game is not None and not schema.supports_game(game)
    block_message = game_block_message(schema=schema, lang=lang) if game_blocked else None

    guild_context = _guild_context(bot=request.app.state.bot, guild_id=guild_id, cog_name=cog_name)
    discord_guild = guild_context.guild
    locked_options = guild_context.locked_options
    cog_translations = get_i18n_service().get_cog_translations(cog_name, lang)

    # Locked options and those the guild's game doesn't use don't appear in the UI
    options_data = [
        build_option_data(
            option=opt,
            config_values=config_values,
            guild=discord_guild,
            cog_translations=cog_translations,
        )
        for opt in (schema.options if game is None else schema.options_for_game(game))
        if opt.key not in locked_options
    ]

    guild_name = discord_guild.name if discord_guild else f"Server {guild_id}"
    preview_data = build_preview_data(
        guild_id=guild_id,
        guild_name=guild_name,
        member_count=discord_guild.member_count if discord_guild else 0,
        user=user,
        member=_resolve_member(discord_guild=discord_guild, user=user),
        now=datetime.now(UTC),
    )

    return get_templates(request).TemplateResponse(
        request=request,
        name="partials/cog_settings.html",
        context={
            **base_context(request, lang),
            "guild_id": guild_id,
            "guild_name": guild_name,
            "cog_name": cog_name,
            "schema": {
                "display_name": cog_translations.get("display_name", schema.display_name),
                "description": cog_translations.get("description", schema.description),
                "icon": schema.icon or "⚙️",
                "toggleable": schema.toggleable,
            },
            "options": options_data,
            "enabled": is_enabled,
            "game_block_message": block_message,
            "game_disabled_cogs": game_disabled_cogs or [],
            "channels": guild_context.channels,
            "voice_channels": guild_context.voice_channels,
            "categories": guild_context.categories,
            "roles": guild_context.roles,
            "assignable_roles": guild_context.assignable_roles,
            "ConfigOptionType": ConfigOptionType,
            "error": error,
            "global_placeholders": GLOBAL_PLACEHOLDERS,
            "color_tags": COLOR_TAGS,
            "preview_data": preview_data,
        },
    )


@router.get("/{guild_id}/cog/{cog_name}", response_class=HTMLResponse)
async def cog_settings(
    request: Request,
    guild_id: int,
    cog_name: str,
    user: GuildAccess,
    session: DbSession,
) -> HTMLResponse:
    """Get the cog configuration partial (HTMX).

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        user (GuildAccess): User with verified access
        session (DbSession): Database session

    Returns:
        HTMLResponse: Partial HTML with cog configuration
    """
    return await _render_cog_settings(
        request=request,
        guild_id=guild_id,
        cog_name=cog_name,
        session=session,
        user=user,
    )


@router.post("/{guild_id}/cog/{cog_name}/toggle", response_class=HTMLResponse)
async def toggle_cog(
    request: Request,
    guild_id: int,
    cog_name: str,
    user: GuildAccess,
    session: DbSession,
) -> HTMLResponse:
    """Toggle cog enabled state.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        user (GuildAccess): User with verified access
        session (DbSession): Database session

    Returns:
        HTMLResponse: Updated partial
    """
    # Validate cog exists before any DB operation
    schema = get_config_schema_service().get_schema(cog_name)
    if not schema:
        raise HTTPException(status_code=404, detail="Cog not found")

    config_service = ConfigService(session)
    async with cog_toggle_locks.acquire((guild_id, cog_name)):
        current = await config_service.is_cog_enabled(guild_id, cog_name)
        new_state = not current
        if new_state and await is_blocked_by_game(
            config_service=config_service, guild_id=guild_id, schema=schema
        ):
            lang = get_browser_language(request)
            return await _render_cog_settings(
                request=request,
                guild_id=guild_id,
                cog_name=cog_name,
                session=session,
                user=user,
                error=game_block_message(schema=schema, lang=lang),
                lang=lang,
            )
        await config_service.set_cog_enabled(guild_id, cog_name, new_state)

        # Commit so the cog sees the change in its own session
        await session.commit()

        # Notify the cog of the change; report it if the bot could not apply it
        apply_error = await notify_cog_toggled(
            request=request, guild_id=guild_id, cog_name=cog_name, enabled=new_state
        )

    return await _render_cog_settings(
        request=request,
        guild_id=guild_id,
        cog_name=cog_name,
        session=session,
        user=user,
        error=apply_error,
    )


@router.post("/{guild_id}/cog/{cog_name}/option/{key}", response_class=HTMLResponse)
async def update_option(
    request: Request,
    guild_id: int,
    cog_name: str,
    key: str,
    user: GuildAccess,
    session: DbSession,
    value: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """Update a configuration option.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        key (str): Option key
        value (str): New value (as form string)
        user (GuildAccess): User with verified access
        session (DbSession): Database session

    Returns:
        HTMLResponse: Updated partial
    """
    schema_service = get_config_schema_service()
    config_service = ConfigService(session)

    schema = schema_service.get_schema(cog_name)
    option = schema.get_option(key) if schema else None
    if not schema or not option:
        raise HTTPException(status_code=404, detail="Option not found")
    game = await game_for_schema(config_service=config_service, guild_id=guild_id, schema=schema)
    option = option if game is None else option.for_game(game)
    if not option:
        return await _render_cog_settings(
            request=request,
            guild_id=guild_id,
            cog_name=cog_name,
            session=session,
            user=user,
            error=f"{key}: {NOT_FOR_GAME}",
        )

    locked_options = get_locked_options(bot=request.app.state.bot, cog_name=cog_name)
    converted_value, guild_error = prepare_option_value(
        request=request,
        guild_id=guild_id,
        option=option,
        value=value,
        locked_options=locked_options,
    )
    if guild_error:
        return await _render_cog_settings(
            request=request,
            guild_id=guild_id,
            cog_name=cog_name,
            session=session,
            user=user,
            error=guild_error,
        )

    success, validation_error = await config_service.set_value(
        guild_id=guild_id, cog_name=cog_name, key=key, value=converted_value
    )

    if not success:
        logger.warning(f"Error saving configuration: {validation_error}")
        return await _render_cog_settings(
            request=request,
            guild_id=guild_id,
            cog_name=cog_name,
            session=session,
            user=user,
            error=validation_error,
        )

    # Commit so the cog sees the changes in its own session
    await session.commit()

    # Notify the cog that a configuration changed; report it if it could not apply it
    apply_error = await notify_cog_config_changed(
        request=request, guild_id=guild_id, cog_name=cog_name, keys=[key]
    )
    game_change = await apply_game_change(
        request=request,
        session=session,
        config_service=config_service,
        guild_id=guild_id,
        cog_name=cog_name,
        keys=[key],
    )
    errors = [apply_error] if apply_error else []
    errors.extend(game_change.errors)

    return await _render_cog_settings(
        request=request,
        guild_id=guild_id,
        cog_name=cog_name,
        session=session,
        user=user,
        error="; ".join(errors) if errors else None,
        game_disabled_cogs=game_change.disabled_cogs,
    )


@router.post("/{guild_id}/cog/{cog_name}/options", response_class=HTMLResponse)
async def update_options_batch(
    request: Request,
    guild_id: int,
    cog_name: str,
    user: GuildAccess,
    session: DbSession,
) -> HTMLResponse:
    """Update multiple configuration options in batch.

    Saves all options to DB first, then notifies the cog once.

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        cog_name (str): Cog name
        user (GuildAccess): User with verified access
        session (DbSession): Database session

    Returns:
        HTMLResponse: Updated partial
    """
    schema_service = get_config_schema_service()
    config_service = ConfigService(session)

    # Validate Content-Type to prevent CSRF attacks
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("application/json"):
        raise HTTPException(
            status_code=415,
            detail="Content-Type must be application/json",
        )

    # Parse JSON body
    try:
        body = await request.json()
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON") from None
    options_to_save = body.get("options", {}) if isinstance(body, dict) else None
    if not isinstance(options_to_save, dict):
        raise HTTPException(status_code=400, detail="'options' must be an object")

    if not options_to_save:
        return await _render_cog_settings(
            request=request,
            guild_id=guild_id,
            cog_name=cog_name,
            session=session,
            user=user,
        )

    saved_keys: list[str] = []
    errors: list[str] = []
    values_to_save: dict[str, Any] = {}
    locked_options = get_locked_options(bot=request.app.state.bot, cog_name=cog_name)

    # Convert and check every option first, then save them in one go
    schema = schema_service.get_schema(cog_name)
    game = (
        await game_for_schema(config_service=config_service, guild_id=guild_id, schema=schema)
        if schema
        else None
    )
    for key, value in options_to_save.items():
        option = schema.get_option(key) if schema else None
        if not option:
            errors.append(f"Option '{key}' not found")
            continue
        option = option if game is None else option.for_game(game)
        if not option:
            errors.append(f"{key}: {NOT_FOR_GAME}")
            continue

        converted_value, guild_error = prepare_option_value(
            request=request,
            guild_id=guild_id,
            option=option,
            value=value,
            locked_options=locked_options,
        )
        if guild_error:
            errors.append(guild_error)
            continue

        values_to_save[key] = converted_value

    if values_to_save:
        saved_keys, validation_errors = await config_service.set_values(
            guild_id=guild_id, cog_name=cog_name, values=values_to_save
        )
        errors.extend(f"{key}: {message}" for key, message in validation_errors.items())

    # Commit all changes at once
    await session.commit()

    # Notify cog once with all changed keys; report it if it could not apply them
    if saved_keys:
        apply_error = await notify_cog_config_changed(
            request=request,
            guild_id=guild_id,
            cog_name=cog_name,
            keys=saved_keys,
        )
        if apply_error:
            errors.append(apply_error)

    game_change = await apply_game_change(
        request=request,
        session=session,
        config_service=config_service,
        guild_id=guild_id,
        cog_name=cog_name,
        keys=saved_keys,
    )
    errors.extend(game_change.errors)

    error_message = "; ".join(errors) if errors else None
    return await _render_cog_settings(
        request=request,
        guild_id=guild_id,
        cog_name=cog_name,
        session=session,
        user=user,
        error=error_message,
        game_disabled_cogs=game_change.disabled_cogs,
    )
