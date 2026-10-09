"""Result of asking the verification API to re-sync its war state."""

from pydantic import BaseModel, ConfigDict, Field


class WarSyncResult(BaseModel):
    """Outcome of a ``POST /sync`` call to the verification API.

    Attributes:
        success (bool): Whether the API answered and reported a successful sync.
        status_code (int): HTTP status code, 0 when the request never completed.
        war_number (int | None): War number the API now holds, when reported.
        war_day (int | None): Current war day the API computed, when reported.
        error_message (str | None): Why the sync failed, when it did.
    """

    model_config = ConfigDict(extra="forbid")

    success: bool = Field(description="Whether the sync succeeded")
    status_code: int = Field(description="HTTP status code, 0 without a response")
    war_number: int | None = Field(default=None, description="War number held by the API")
    war_day: int | None = Field(default=None, description="War day computed by the API")
    error_message: str | None = Field(default=None, description="Failure reason")
