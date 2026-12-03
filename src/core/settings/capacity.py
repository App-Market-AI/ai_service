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
