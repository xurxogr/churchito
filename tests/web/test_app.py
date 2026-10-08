"""Tests for the web application."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from discord_bot.common.core import AppSettings
from discord_bot.common.services.embed_builder import DEFAULT_EMBED_COLOR_HEX
from discord_bot.health.status import BotStatus
from discord_bot.web.app import create_app, lifespan


class TestCreateApp:
    """Tests for create_app."""

    def test_creates_fastapi_app(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
        mock_bot: MagicMock,
    ) -> None:
        """Test that it creates a FastAPI application."""
        app = create_app(test_app_settings, mock_db_service, mock_bot)

        assert app is not None
        assert app.title == "Bot Dashboard"
        assert app.state.settings == test_app_settings
        assert app.state.db_service == mock_db_service
        assert app.state.bot == mock_bot

    def test_registers_template_globals(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Templates get i18n helpers and the shared default embed color."""
        app = create_app(test_app_settings, mock_db_service)

        template_globals = app.state.templates.env.globals
        assert callable(template_globals["_"])
        assert "LANGUAGES" in template_globals
        assert template_globals["DEFAULT_EMBED_COLOR"] == DEFAULT_EMBED_COLOR_HEX

    def test_creates_app_without_bot(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test that it creates application without bot."""
        app = create_app(test_app_settings, mock_db_service)

        assert app is not None
        assert app.state.bot is None

    def test_generates_secret_key_if_not_set_in_development(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test that it generates secret_key if not configured and https_only is off."""
        test_app_settings.web.secret_key = ""
        test_app_settings.web.https_only = False

        with patch("discord_bot.web.app.logger") as mock_logger:
            app = create_app(test_app_settings, mock_db_service)

            assert app is not None
            # Verify warning was logged
            warning_calls = [
                call
                for call in mock_logger.warning.call_args_list
                if "WEB__SECRET_KEY" in str(call)
            ]
            assert len(warning_calls) > 0

    def test_refuses_to_start_without_secret_key_in_production(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test that https_only deployments fail fast when secret_key is missing."""
        test_app_settings.web.secret_key = ""
        test_app_settings.web.https_only = True

        with pytest.raises(ValueError, match="WEB__SECRET_KEY"):
            create_app(test_app_settings, mock_db_service)

    async def test_lifespan_closes_oauth_client_on_shutdown(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Shutting the app down releases the shared OAuth HTTP client."""
        app = create_app(test_app_settings, mock_db_service)

        with patch("discord_bot.web.app.close_oauth_client") as close_oauth_client:
            async with lifespan(app):
                close_oauth_client.assert_not_called()

        close_oauth_client.assert_awaited_once_with()

    def test_includes_routers(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test that it includes routers."""
        app = create_app(test_app_settings, mock_db_service)

        # FastAPI >= 0.138 nests included routes under an internal _IncludedRouter
        # instead of flattening them into ``app.routes``, so introspecting paths is
        # version-fragile. Verify inclusion via behavior instead: a route from the
        # auth router must resolve (not 404), even if it redirects.
        client = TestClient(app, follow_redirects=False)
        response = client.get("/auth/login")
        assert response.status_code != 404

    def test_health_check_endpoint(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test the health check endpoint."""
        app = create_app(test_app_settings, mock_db_service)
        client = TestClient(app)

        response = client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_check_reports_bot_status(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """With a bot attached the endpoint returns its vitals."""
        bot = MagicMock()
        status = BotStatus(
            status="ok",
            gateway="connected",
            disconnected_for_seconds=None,
            latency_ms=42,
            guilds=3,
            health_check="running",
            problems=[],
        )
        app = create_app(test_app_settings, mock_db_service, bot)
        client = TestClient(app, client=("127.0.0.1", 50000))

        with patch("discord_bot.web.app.build_status", return_value=status) as build:
            response = client.get("/health")

        build.assert_called_once_with(bot=bot)
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["guilds"] == 3
        assert body["latency_ms"] == 42

    def test_health_check_hides_vitals_from_remote_clients(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """The endpoint is public, so remote callers only learn whether the service is up."""
        status = BotStatus(
            status="ok",
            gateway="connected",
            disconnected_for_seconds=None,
            latency_ms=42,
            guilds=3,
            health_check="running",
            problems=[],
        )
        app = create_app(test_app_settings, mock_db_service, MagicMock())
        client = TestClient(app, client=("203.0.113.7", 50000))

        with patch("discord_bot.web.app.build_status", return_value=status):
            response = client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_health_check_fails_when_bot_is_unhealthy(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Docker only sees the status code, so an unhealthy bot must be a 503."""
        status = BotStatus(
            status="error",
            gateway="closed",
            disconnected_for_seconds=None,
            latency_ms=None,
            guilds=0,
            health_check="stopped",
            problems=["bot connection closed"],
        )
        app = create_app(test_app_settings, mock_db_service, MagicMock())
        client = TestClient(app, client=("203.0.113.7", 50000))

        with patch("discord_bot.web.app.build_status", return_value=status):
            response = client.get("/health")

        assert response.status_code == 503
        assert response.json() == {"status": "error"}

    def test_http_exception_handler(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test the HTTP exception handler with protected route."""
        from fastapi import HTTPException

        app = create_app(test_app_settings, mock_db_service)

        # Add a route that raises HTTPException
        @app.get("/test-http-error")
        async def raise_http_error() -> None:
            raise HTTPException(status_code=403, detail="Test error")

        client = TestClient(app)
        response = client.get("/test-http-error")

        assert response.status_code == 403
        assert "text/html" in response.headers.get("content-type", "")
        # 4xx error details are shown
        assert "Test error" in response.text

    def test_http_exception_handler_hides_5xx_details(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test that 5xx errors don't expose internal details."""
        from fastapi import HTTPException

        app = create_app(test_app_settings, mock_db_service)

        @app.get("/test-server-error")
        async def raise_server_error() -> None:
            raise HTTPException(status_code=500, detail="Database connection failed: host=secret")

        client = TestClient(app)
        response = client.get("/test-server-error")

        assert response.status_code == 500
        # Should not expose technical details
        assert "Database" not in response.text
        assert "secret" not in response.text
        # Should show generic message
        assert "Internal server error" in response.text

    def test_generic_exception_handler(
        self,
        test_app_settings: AppSettings,
        mock_db_service: MagicMock,
    ) -> None:
        """Test that unhandled exceptions don't expose details."""
        app = create_app(test_app_settings, mock_db_service)

        @app.get("/test-unhandled")
        async def raise_unhandled() -> None:
            raise ValueError("Sensitive internal error with secrets")

        client = TestClient(app, raise_server_exceptions=False)
        response = client.get("/test-unhandled")

        assert response.status_code == 500
        # Should not expose internal error
        assert "Sensitive" not in response.text
        assert "secrets" not in response.text
        # Should show generic message
        assert "Internal server error" in response.text
