"""OAuth authentication routes with Discord."""

import logging
import secrets
import time
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from discord_bot.common.utils.shared_http_client import SharedAsyncClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

DISCORD_API_BASE = "https://discord.com/api/v10"
DISCORD_OAUTH_AUTHORIZE = "https://discord.com/api/oauth2/authorize"
DISCORD_OAUTH_TOKEN_URL = "https://discord.com/api/oauth2/token"  # noqa: S105

# Maximum time to complete OAuth flow (10 minutes)
OAUTH_STATE_MAX_AGE = 600

# Bound for each request to Discord during the token exchange
OAUTH_HTTP_TIMEOUT_SECONDS = 10.0

# One client for every login keeps the TLS connection to Discord warm across callbacks
_shared_client = SharedAsyncClient(timeout=OAUTH_HTTP_TIMEOUT_SECONDS)


def get_client() -> httpx.AsyncClient:
    """Return the shared HTTP client used for the OAuth token exchange.

    Returns:
        httpx.AsyncClient: Shared client with a reusable connection pool.
    """
    return _shared_client.client()


async def close_client() -> None:
    """Close the shared HTTP client (call on application shutdown)."""
    await _shared_client.aclose()


@router.get("/login")
async def login(request: Request) -> RedirectResponse:
    """Start the OAuth flow with Discord.

    Args:
        request (Request): FastAPI request

    Returns:
        RedirectResponse: Redirect to Discord for authentication
    """
    settings = request.app.state.settings.web

    if not settings.client_id:
        raise HTTPException(status_code=500, detail="OAuth not configured")

    state = secrets.token_urlsafe(32)
    request.session["oauth_state"] = {
        "value": state,
        "created_at": time.time(),
    }

    params = {
        "client_id": settings.client_id,
        "redirect_uri": settings.redirect_uri,
        "response_type": "code",
        "scope": "identify",
        "state": state,
    }

    url = f"{DISCORD_OAUTH_AUTHORIZE}?{urlencode(params)}"
    return RedirectResponse(url=url)


@router.get("/callback")
async def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Handle the OAuth callback from Discord.

    Args:
        request (Request): FastAPI request
        code (str | None): Authorization code
        state (str | None): State for CSRF verification
        error (str | None): OAuth error if any

    Returns:
        RedirectResponse: Redirect to dashboard or login
    """
    root_path = request.scope.get("root_path", "")

    if error:
        # Sanitize error to prevent log injection (limit length, remove newlines)
        safe_error = str(error)[:100].replace("\n", " ").replace("\r", " ")
        logger.warning(f"Error in OAuth callback: {safe_error}")
        return RedirectResponse(url=f"{root_path}/login?error=oauth_denied")

    if not code:
        return RedirectResponse(url=f"{root_path}/login?error=no_code")

    stored_state_data = request.session.get("oauth_state")
    if not stored_state_data or not isinstance(stored_state_data, dict):
        logger.warning("OAuth state not found in session")
        return RedirectResponse(url=f"{root_path}/login?error=invalid_state")

    stored_state = stored_state_data.get("value")
    created_at = stored_state_data.get("created_at", 0)

    # Verify the state has not expired
    if time.time() - created_at > OAUTH_STATE_MAX_AGE:
        logger.warning("OAuth state expired")
        request.session.pop("oauth_state", None)
        return RedirectResponse(url=f"{root_path}/login?error=state_expired")

    # Constant-time comparison so response timing does not leak the stored state
    if (
        not state
        or not isinstance(stored_state, str)
        or not secrets.compare_digest(state, stored_state)
    ):
        logger.warning("Invalid OAuth state")
        return RedirectResponse(url=f"{root_path}/login?error=invalid_state")

    request.session.pop("oauth_state", None)

    settings = request.app.state.settings.web

    try:
        client = get_client()
        token_response = await client.post(
            DISCORD_OAUTH_TOKEN_URL,
            data={
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.redirect_uri,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        token_response.raise_for_status()
        tokens = token_response.json()

        access_token = tokens["access_token"]

        user_response = await client.get(
            f"{DISCORD_API_BASE}/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        user_response.raise_for_status()
        user_data = user_response.json()

        # Store only user info in session (small, fits in cookie)
        # Guild membership is verified via bot when needed
        request.session["user"] = {
            "id": user_data["id"],
            "username": user_data["username"],
            "avatar": user_data.get("avatar"),
        }

        logger.info(f"User authenticated: {user_data['username']} (ID: {user_data['id']})")

        # Use status_code=303 (See Other) to ensure proper redirect after POST-like operation
        return RedirectResponse(url=f"{root_path}/dashboard", status_code=303)

    except httpx.HTTPStatusError as e:
        logger.exception(f"HTTP error in OAuth: {e.response.status_code}")
        return RedirectResponse(url=f"{root_path}/login?error=api_error")
    except Exception:
        logger.exception("Error in OAuth callback")
        return RedirectResponse(url=f"{root_path}/login?error=unknown")


@router.post("/logout")
async def logout(request: Request) -> RedirectResponse:
    """Log out the user.

    POST only (with the CSRF token) so a third-party page cannot end the session
    with a plain link or image request.

    Args:
        request (Request): FastAPI request

    Returns:
        RedirectResponse: Redirect to the login page
    """
    root_path = request.scope.get("root_path", "")
    request.session.clear()
    return RedirectResponse(url=f"{root_path}/", status_code=303)
