"""Tests for the complete OAuth flow."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI, Request

from discord_bot.web.auth import oauth
from discord_bot.web.auth.oauth import (
    OAUTH_HTTP_TIMEOUT_SECONDS,
    OAUTH_STATE_MAX_AGE,
    callback,
    close_client,
    get_client,
)


class TestOAuthCallbackFlow:
    """Tests for the OAuth callback flow."""

    @pytest.fixture
    def mock_request(self, simple_app: FastAPI) -> MagicMock:
        """Create mock request with session.

        Args:
            simple_app (FastAPI): Application

        Returns:
            MagicMock: Mock request
        """
        request = MagicMock(spec=Request)
        request.app = simple_app
        request.session = {
            "oauth_state": {
                "value": "valid_state",
                "created_at": time.time(),
            }
        }
        request.scope = {"root_path": ""}
        return request

    async def test_callback_success_flow(
        self, mock_request: MagicMock, simple_app: FastAPI
    ) -> None:
        """Test successful callback flow."""
        mock_token_response = MagicMock()
        mock_token_response.json.return_value = {
            "access_token": "test_token",
            "token_type": "Bearer",
        }
        mock_token_response.raise_for_status = MagicMock()

        mock_user_response = MagicMock()
        mock_user_response.json.return_value = {
            "id": "123456789",
            "username": "testuser",
            "avatar": "abc123",
        }
        mock_user_response.raise_for_status = MagicMock()

        with patch("discord_bot.web.auth.oauth.get_client") as mock_client:
            mock_instance = AsyncMock()
            mock_instance.post.return_value = mock_token_response
            # Only user info is fetched now (no guilds)
            mock_instance.get.return_value = mock_user_response
            mock_client.return_value = mock_instance

            response = await callback(mock_request, code="valid_code", state="valid_state")

            assert response.status_code == 303
            assert response.headers["location"] == "/dashboard"

            # Verify user was saved in session (no guilds - too large for cookie)
            user = mock_request.session["user"]
            assert user["id"] == "123456789"
            assert user["username"] == "testuser"
            assert user["avatar"] == "abc123"
            assert "guilds" not in user  # Guilds are no longer stored in session
            mock_client.assert_called_once_with()

    async def test_callback_http_error(self, mock_request: MagicMock, simple_app: FastAPI) -> None:
        """Test callback with HTTP error."""
        mock_response = MagicMock()
        mock_response.status_code = 401

        with patch("discord_bot.web.auth.oauth.get_client") as mock_client:
            mock_instance = AsyncMock()
            mock_instance.post.return_value = mock_response
            mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "Unauthorized", request=MagicMock(), response=mock_response
            )
            mock_client.return_value = mock_instance

            response = await callback(mock_request, code="valid_code", state="valid_state")

            assert response.status_code == 307
            assert "error=api_error" in response.headers["location"]

    async def test_callback_generic_error(
        self, mock_request: MagicMock, simple_app: FastAPI
    ) -> None:
        """Test callback with generic error."""
        with patch("discord_bot.web.auth.oauth.get_client") as mock_client:
            mock_instance = AsyncMock()
            mock_instance.post.side_effect = Exception("Network error")
            mock_client.return_value = mock_instance

            response = await callback(mock_request, code="valid_code", state="valid_state")

            assert response.status_code == 307
            assert "error=unknown" in response.headers["location"]

    async def test_shared_client_is_reused_and_bounded(self) -> None:
        """Every login reuses one client whose requests time out on a hung Discord API."""
        await close_client()
        try:
            first = get_client()
            assert get_client() is first
            assert first.timeout == httpx.Timeout(OAUTH_HTTP_TIMEOUT_SECONDS)
            assert oauth._shared_client.is_open
        finally:
            await close_client()
        assert not oauth._shared_client.is_open
        assert first.is_closed

    async def test_callback_with_oauth_error(self, mock_request: MagicMock) -> None:
        """Test callback with OAuth error."""
        response = await callback(mock_request, error="access_denied")
        assert response.status_code == 307
        assert "error=oauth_denied" in response.headers["location"]

    async def test_callback_without_code(self, mock_request: MagicMock) -> None:
        """Test callback without code."""
        response = await callback(mock_request, code=None)
        assert response.status_code == 307
        assert "error=no_code" in response.headers["location"]

    async def test_callback_invalid_state(self, mock_request: MagicMock) -> None:
        """Test callback with invalid state."""
        response = await callback(mock_request, code="test", state="wrong_state")
        assert response.status_code == 307
        assert "error=invalid_state" in response.headers["location"]

    async def test_callback_compares_state_in_constant_time(self, mock_request: MagicMock) -> None:
        """The state check must not leak how many leading characters matched."""
        with patch(
            "discord_bot.web.auth.oauth.secrets.compare_digest", return_value=False
        ) as compare:
            response = await callback(mock_request, code="test", state="valid_state")

        compare.assert_called_once_with("valid_state", "valid_state")
        assert "error=invalid_state" in response.headers["location"]

    async def test_callback_rejects_a_non_string_stored_state(
        self, mock_request: MagicMock
    ) -> None:
        """A corrupted session value is treated as an invalid state, not a crash."""
        mock_request.session["oauth_state"]["value"] = 12345

        response = await callback(mock_request, code="test", state="12345")

        assert response.status_code == 307
        assert "error=invalid_state" in response.headers["location"]

    async def test_callback_missing_state(self, mock_request: MagicMock) -> None:
        """Test callback without state in session."""
        mock_request.session = {}
        response = await callback(mock_request, code="test", state="any")
        assert response.status_code == 307
        assert "error=invalid_state" in response.headers["location"]

    async def test_callback_expired_state(self, mock_request: MagicMock) -> None:
        """Test callback with expired state."""
        mock_request.session = {
            "oauth_state": {
                "value": "valid_state",
                "created_at": time.time() - OAUTH_STATE_MAX_AGE - 1,
            }
        }
        response = await callback(mock_request, code="test", state="valid_state")
        assert response.status_code == 307
        assert "error=state_expired" in response.headers["location"]
        # Verify state was cleared from session
        assert "oauth_state" not in mock_request.session
