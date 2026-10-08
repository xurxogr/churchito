"""Web dashboard configuration."""

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Minimum valid Discord snowflake (approximately January 2015)
# Discord snowflakes encode timestamp from their epoch (1420070400000)
MIN_DISCORD_SNOWFLAKE = 10_000_000_000_000_000  # ~17 digits minimum

# Session cookies and CSRF tokens are signed with secret_key: anyone who guesses
# it can forge a login as any user. 32 characters (~192 bits of token_urlsafe
# output) is the floor for a production key.
MIN_SECRET_KEY_LENGTH = 32

# Values shipped in templates and docs that must never reach production.
PLACEHOLDER_SECRET_KEYS = frozenset(
    {
        "change-this-secret-key",
        "your-secret-key-here",
        "random-secret-key",
        "changeme",
        "secret",
    }
)


class WebSettings(BaseModel):
    """Configuration for web dashboard with Discord OAuth."""

    enabled: bool = Field(
        description="Enable the web dashboard",
        default=False,
    )
    host: str = Field(
        description="Host for the web server",
        default="0.0.0.0",  # noqa: S104 - Intentional for server binding
    )
    port: int = Field(
        description="Port for the web server",
        default=8000,
    )
    root_path: str = Field(
        description="Base path when served behind a proxy (e.g., /bot)",
        default="",
    )
    secret_key: str = Field(
        description=(
            "Secret key for signing session cookies. Required when https_only is True; "
            "auto-generated per process (sessions reset on restart) only for local "
            "development with https_only=False."
        ),
        default="",
    )
    client_id: str = Field(
        description="Discord OAuth application client ID",
        default="",
    )
    client_secret: str = Field(
        description="Discord OAuth application client secret",
        default="",
    )
    redirect_uri: str = Field(
        description="OAuth redirect URI (e.g., http://localhost:8000/auth/callback)",
        default="http://localhost:8000/auth/callback",
    )
    owner_ids: list[int] = Field(
        description="User IDs with admin access to the dashboard",
        default_factory=list,
    )
    https_only: bool = Field(
        description="Only send session cookie over HTTPS (use True in production)",
        default=True,
    )
    session_max_age: int = Field(
        description="Maximum session duration in seconds (default: 2 hours)",
        default=7200,
    )
    trusted_hosts: list[str] = Field(
        description=(
            "Trusted hosts for proxy headers (X-Forwarded-For, X-Forwarded-Proto). "
            "List the reverse proxy's address so only it can set them; '*' trusts every "
            "client and lets anyone forge their IP (bypassing rate limits)."
        ),
        default_factory=lambda: ["127.0.0.1"],
    )
    rate_limit_enabled: bool = Field(
        description=(
            "Enable internal rate limiting. NOTE: The rate limiter uses local memory, "
            "so it does NOT scale in multi-worker deployments. In production with multiple "
            "workers, disable this and use external rate limiting (nginx, Cloudflare, etc.)."
        ),
        default=True,
    )

    @field_validator("owner_ids")
    @classmethod
    def validate_owner_ids(cls, v: list[int]) -> list[int]:
        """Validate that owner_ids are valid Discord snowflakes.

        Args:
            v (list[int]): List of IDs

        Returns:
            list[int]: Validated list

        Raises:
            ValueError: If any ID is not a valid snowflake
        """
        for user_id in v:
            if user_id < MIN_DISCORD_SNOWFLAKE:
                raise ValueError(
                    f"owner_id {user_id} is not a valid Discord snowflake "
                    f"(must be >= {MIN_DISCORD_SNOWFLAKE})"
                )
        return v

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key_not_placeholder(cls, v: str) -> str:
        """Reject the placeholder keys that ship in config templates and docs.

        Args:
            v (str): Configured secret key

        Returns:
            str: The validated key

        Raises:
            ValueError: If the key is a known placeholder
        """
        if v.strip().lower() in PLACEHOLDER_SECRET_KEYS:
            raise ValueError(
                "secret_key (WEB__SECRET_KEY) is still the placeholder value; generate one with "
                "`python -c 'import secrets; print(secrets.token_urlsafe(48))'`"
            )
        return v

    @model_validator(mode="after")
    def validate_secret_key_required(self) -> WebSettings:
        """Require a real secret_key for a production (https_only) dashboard.

        Without a persistent key each process signs sessions and CSRF cookies with a
        different random key, silently invalidating them across workers and restarts.
        A short key is brute-forceable and lets an attacker forge any session.

        Returns:
            WebSettings: The validated settings

        Raises:
            ValueError: If the dashboard is enabled with https_only and the key is
                missing or shorter than MIN_SECRET_KEY_LENGTH
        """
        if not (self.enabled and self.https_only):
            return self
        if not self.secret_key:
            raise ValueError(
                "secret_key (WEB__SECRET_KEY) is required when the web dashboard is "
                "enabled with https_only=True; set it or disable https_only for local development"
            )
        if len(self.secret_key) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"secret_key (WEB__SECRET_KEY) must be at least {MIN_SECRET_KEY_LENGTH} "
                "characters when https_only=True; generate one with "
                "`python -c 'import secrets; print(secrets.token_urlsafe(48))'`"
            )
        return self

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "enabled": True,
                "host": "0.0.0.0",  # noqa: S104
                "port": 8000,
                "root_path": "/bot",
                "secret_key": "<output of secrets.token_urlsafe(48)>",
                "client_id": "your-discord-client-id",
                "client_secret": "your-discord-client-secret",
                "redirect_uri": "http://localhost:8000/auth/callback",
                "owner_ids": [123456789012345678],
                "https_only": True,
                "session_max_age": 7200,
                "trusted_hosts": ["127.0.0.1"],
                "rate_limit_enabled": False,
            }
        },
    )
