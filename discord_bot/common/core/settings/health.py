"""Self-check and self-restart of the bot process.

Both knobs are global to the process (loaded cogs, command tree, what Discord
has published per guild, the gateway connection itself), so their values are
decided by the operator in the config file, never per guild from the dashboard.
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Below this the check would poll Discord for every guild too often.
MIN_INTERVAL_MINUTES = 5

# discord.py reconnects on its own after a drop; only an outage much longer
# than its backoff means the process is stuck and a restart is the way out.
DEFAULT_GATEWAY_TIMEOUT_MINUTES = 10


class HealthSettings(BaseModel):
    """Configuration for the periodic health check and the gateway watchdog."""

    interval_minutes: int = Field(
        description=(
            "Minutes between health checks of cogs and guild commands. "
            f"0 disables the check; otherwise at least {MIN_INTERVAL_MINUTES}."
        ),
        default=0,
    )

    gateway_timeout_minutes: int = Field(
        description=(
            "Minutes the gateway may stay disconnected before the process exits "
            "so the container restarts it. 0 disables the watchdog."
        ),
        default=DEFAULT_GATEWAY_TIMEOUT_MINUTES,
        ge=0,
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "interval_minutes": 60,
                "gateway_timeout_minutes": DEFAULT_GATEWAY_TIMEOUT_MINUTES,
            }
        },
    )

    @field_validator("interval_minutes")
    @classmethod
    def validate_interval(cls, v: int) -> int:
        """Accept 0 (disabled) or an interval of at least the minimum.

        Args:
            v (int): Configured minutes.

        Returns:
            int: The validated value.

        Raises:
            ValueError: If the value is negative or shorter than the minimum.
        """
        if v == 0:
            return v
        if v < MIN_INTERVAL_MINUTES:
            raise ValueError(
                f"interval_minutes must be 0 (disabled) or at least {MIN_INTERVAL_MINUTES}"
            )
        return v

    @property
    def enabled(self) -> bool:
        """Whether the periodic check runs.

        Returns:
            bool: True when an interval is configured.
        """
        return self.interval_minutes > 0

    @property
    def interval_seconds(self) -> float:
        """Configured interval in seconds, for the sleeping loop.

        Returns:
            float: Interval in seconds.
        """
        return float(self.interval_minutes * 60)

    @property
    def watchdog_enabled(self) -> bool:
        """Whether a long gateway outage ends the process.

        Returns:
            bool: True when a timeout is configured.
        """
        return self.gateway_timeout_minutes > 0

    @property
    def gateway_timeout_seconds(self) -> float:
        """Configured gateway timeout in seconds.

        Returns:
            float: Timeout in seconds, 0 when disabled.
        """
        return float(self.gateway_timeout_minutes * 60)
