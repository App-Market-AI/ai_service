from pydantic import BaseModel, Field


class CapacitySettings(BaseModel):
    """Настройки глобальной и пользовательской ёмкости."""

    # Ограничения отдельного tenant.

    TENANT_MAX_ACTIVE_RUNS: int = Field(
        default=5,
        ge=1,
    )

    TENANT_MAX_PENDING_RUNS: int = Field(
        default=20,
        ge=1,
    )

    TENANT_MAX_OUTSTANDING_RUNS: int = Field(
        default=25,
        ge=1,
    )

    # Глобальные ограничения AI Service.

    GLOBAL_MAX_ACTIVE_RUNS: int = Field(
        default=200,
        ge=1,
    )

    GLOBAL_MAX_PENDING_RUNS: int = Field(
        default=1000,
        ge=1,
    )

    GLOBAL_MAX_OUTSTANDING_RUNS: int = Field(
        default=1200,
        ge=1,
    )

    # Настройки планирования.

    SCHEDULER_DEFAULT_TENANT_WEIGHT: int = Field(
        default=1,
        ge=1,
    )

    SCHEDULER_MAX_TENANT_WEIGHT: int = Field(
        default=10,
        ge=1,
    )

    # Rebalancer
    CAPACITY_REBALANCER_ENABLED: bool = False

    CAPACITY_REBALANCER_INTERVAL_SECONDS: int = Field(
        default=5,
        ge=1,
        le=300,
    )

    CAPACITY_REBALANCER_TIMEOUT_SECONDS: float = Field(
        default=3.0,
        gt=0,
        le=30,
    )

    CAPACITY_REBALANCER_TARGET_PRESSURE_PERCENT: int = Field(
        default=90,
        ge=1,
        le=100,
    )

    CAPACITY_REBALANCER_DONOR_PRESSURE_PERCENT: int = Field(
        default=50,
        ge=0,
        le=99,
    )

    CAPACITY_REBALANCER_MAX_ACTIVE_TRANSFER: int = Field(
        default=5,
        ge=1,
        le=2**31 - 1,
    )

    CAPACITY_REBALANCER_MAX_PENDING_TRANSFER: int = Field(
        default=20,
        ge=1,
        le=2**31 - 1,
    )

    CAPACITY_REBALANCER_MAX_OUTSTANDING_TRANSFER: int = Field(
        default=25,
        ge=1,
        le=2**31 - 1,
    )

    CAPACITY_REBALANCER_MIN_ACTIVE: int = Field(
        default=5,
        ge=1,
        le=2**31 - 1,
    )

    CAPACITY_REBALANCER_MIN_PENDING: int = Field(
        default=20,
        ge=1,
        le=2**31 - 1,
    )

    CAPACITY_REBALANCER_MIN_OUTSTANDING: int = Field(
        default=25,
        ge=1,
        le=2**31 - 1,
    )

    CAPACITY_REBALANCER_LEADER_LOCK_ID: int = Field(
        default=40_003_002,
        ge=1,
        le=2**63 - 1,
    )
