"""Dependencies for FastAPI dependency injection."""

import logging
from collections.abc import AsyncGenerator
from typing import Annotated, Any

import discord
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from discord_bot.common.models import Guild as GuildModel
from discord_bot.common.models import GuildConfig

logger = logging.getLogger(__name__)


class NotAuthenticatedException(Exception):
    """Exception to indicate the user is not authenticated.

    Used instead of HTTPException to allow redirection to login
    instead of showing a 401 error page.
    """

    pass


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession]:
    """Get a database session.

    Args:
        request (Request): FastAPI request

    Yields:
        AsyncSession: Database session
    """
    db_service = request.app.state.db_service
    # FastAPI closes this dependency generator (via AsyncExitStack.aclose), so the
    # `async with` cleanup is guaranteed to run despite the ASYNC119 warning.
    async with db_service.session() as session:
        yield session  # noqa: ASYNC119


async def get_current_user(request: Request) -> dict[str, Any] | None:
    """Get the current user from the session.

    Args:
        request (Request): FastAPI request

    Returns:
        dict[str, Any] | None: User data or None if not authenticated
    """
    user = request.session.get("user")
    logger.debug(f"Session keys: {list(request.session.keys())}")
    logger.debug(f"User in session: {user.get('username') if user else None}")
    return user


async def require_auth(
    user: Annotated[dict[str, Any] | None, Depends(get_current_user)],
) -> dict[str, Any]:
    """Require authentication.

    Args:
        user (dict[str, Any] | None): Current user from session

    Returns:
        dict[str, Any]: User data

    Raises:
        NotAuthenticatedException: If not authenticated (results in redirect to login)
    """
    if user is None:
        raise NotAuthenticatedException()
    return user


def is_bot_owner(request: Request, user: dict[str, Any]) -> bool:
    """Check whether the user is one of the configured bot owners.

    Args:
        request (Request): FastAPI request
        user (dict[str, Any]): Authenticated user

    Returns:
        bool: True if the user's ID is in settings.web.owner_ids
    """
    user_id = int(user.get("id", 0))
    return user_id in request.app.state.settings.web.owner_ids


def require_bot_owner(request: Request, user: dict[str, Any]) -> dict[str, Any]:
    """Require the user to be a bot owner.

    Use for actions whose effect is global to the bot process (not scoped to a
    single guild), which guild-level admins must not be able to trigger.

    Args:
        request (Request): FastAPI request
        user (dict[str, Any]): Authenticated user

    Returns:
        dict[str, Any]: User data

    Raises:
        HTTPException: If the user is not a bot owner
    """
    if not is_bot_owner(request=request, user=user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only bot owners can perform this action",
        )
    return user


async def require_guild_access(
    request: Request,
    guild_id: int,
    user: Annotated[dict[str, Any], Depends(require_auth)],
) -> dict[str, Any]:
    """Verify that the user has access to the guild.

    Access is granted if the user:
    - Is the bot owner (defined in config)
    - Is the one who invited the bot to this server
    - Is the server owner
    - Has one of the admin roles configured for the bot

    Args:
        request (Request): FastAPI request
        guild_id (int): Guild ID
        user (dict[str, Any]): Authenticated user

    Returns:
        dict[str, Any]: User data

    Raises:
        HTTPException: If access is denied
    """
    user_id = int(user.get("id", 0))

    # 1. Check if user is bot owner (from config)
    if is_bot_owner(request=request, user=user):
        return user

    # 2. Check if bot is in the guild
    bot = request.app.state.bot
    discord_guild = bot.get_guild(guild_id) if bot else None
    if not discord_guild:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to manage this server",
        )

    # 3. Check if user is guild owner
    if discord_guild.owner_id == user_id:
        return user

    # Read everything the remaining checks need in one short session, so the
    # Discord member fetch below never runs with a database connection held
    db_service = request.app.state.db_service
    async with db_service.session() as session:
        result = await session.execute(
            select(GuildModel.invited_by_id).where(GuildModel.id == guild_id)
        )
        invited_by_id = result.scalar_one_or_none()
        result = await session.execute(
            select(GuildConfig.value).where(
                GuildConfig.guild_id == guild_id,
                GuildConfig.cog_name == "bot",
                GuildConfig.key == "admin_roles",
            )
        )
        admin_roles_config = result.scalar_one_or_none()

    # 4. Check if user is the one who invited the bot
    if invited_by_id == user_id:
        return user

    # 5. Check if user has one of the configured admin roles
    if admin_roles_config:
        admin_role_ids = set(admin_roles_config)
        # The member cache is authoritative once the guild has been chunked
        # (members intent); only fall back to the API while it is incomplete
        member = discord_guild.get_member(user_id)
        if member is None and not discord_guild.chunked:
            try:
                member = await discord_guild.fetch_member(user_id)
            except discord.HTTPException:
                member = None
        if member:
            user_role_ids = {role.id for role in member.roles}
            if user_role_ids & admin_role_ids:
                return user

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You don't have permission to manage this server",
    )


DbSession = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUser = Annotated[dict[str, Any] | None, Depends(get_current_user)]
RequireAuth = Annotated[dict[str, Any], Depends(require_auth)]
