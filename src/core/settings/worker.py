from pydantic import BaseModel, Field


class WorkerSettings(BaseModel):
    """Настройки выполнения аналитических исследований."""

    WORKER_MAX_ACTIVE_RUNS: int = Field(
        default=50,
        ge=1,
    )

    WORKER_POLL_INTERVAL_SECONDS: float = Field(
        default=0.5,
        gt=0,
        allow_inf_nan=False,
    )

    WORKER_CLAIM_BATCH_SIZE: int = Field(
        default=10,
        ge=1,
    )

    WORKER_LEASE_SECONDS: int = Field(
        default=60,
        ge=1,
    )

    WORKER_HEARTBEAT_SECONDS: int = Field(
        default=15,
        ge=1,
    )

    WORKER_MAX_ATTEMPTS: int = Field(
        default=3,
        ge=3,
        le=3,
    )

    WORKER_SHUTDOWN_GRACE_SECONDS: int = Field(
        default=30,
        ge=0,
    )

    WORKER_LEASE_SAFETY_MARGIN_SECONDS: int = Field(
        default=5,
        ge=1,
    )


class SweeperSettings(BaseModel):
    """Настройки восстановления исследований."""

    SWEEPER_INTERVAL_SECONDS: float = Field(
        default=10.0,
        gt=0,
        allow_inf_nan=False,
    )

    SWEEPER_BATCH_SIZE: int = Field(
        default=100,
        ge=1,
        le=1000,
    )

    SWEEPER_LEADERSHIP_ENABLED: bool = True

    SWEEPER_LEADERSHIP_LOCK_ID: int = Field(
        default=40003001,
        ge=1,
        le=9223372036854775807,
    )

    SWEEPER_SHUTDOWN_GRACE_SECONDS: int = Field(
        default=10,
        ge=0,
    )
