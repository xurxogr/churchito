"""Verification configuration."""

from pydantic import BaseModel, ConfigDict, Field

VERIFY_PATH_SUFFIX = "/verify"
SYNC_PATH_SUFFIX = "/sync"


class VerificationSettings(BaseModel):
    """Configuration for external verification service."""

    api_url: str = Field(
        description="Verification API endpoint URL (empty to disable)",
        default="",
    )
    api_key: str = Field(
        description="API key for authentication (sent as X-API-Key header)",
        default="",
    )
    api_timeout: int = Field(
        description="Timeout in seconds for API calls",
        default=30,
        gt=0,
        le=120,
    )
    sync_url: str = Field(
        description=(
            "War sync endpoint URL (POST). Empty derives it from api_url by replacing "
            "the trailing '/verify' with '/sync'"
        ),
        default="",
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "api_url": "https://api.example.com/foxhole/verify",
                "api_key": "your-api-key",
                "api_timeout": 30,
                "sync_url": "",
            }
        },
    )

    def resolved_sync_url(self) -> str:
        """The URL to notify when a war starts or ends.

        Returns:
            str: ``sync_url`` when set, the ``/sync`` sibling of ``api_url`` when
                that ends in ``/verify``, or an empty string when neither applies.
        """
        if self.sync_url:
            return self.sync_url
        verify_url = self.api_url.rstrip("/")
        if verify_url.endswith(VERIFY_PATH_SUFFIX):
            return verify_url[: -len(VERIFY_PATH_SUFFIX)] + SYNC_PATH_SUFFIX
        return ""
