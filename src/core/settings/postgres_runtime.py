from typing import Self

from pydantic import (
    BaseModel,
    Field,
    SecretStr,
    model_validator,
)


class PostgresRuntimeSettings(BaseModel):
    """Настройки ограниченных PostgreSQL-подключений."""

    POSTGRES_RUNTIME_ENABLED: bool = False

    # Public API.
    POSTGRES_API_PASSWORD: SecretStr | None = None

    POSTGRES_API_POOL_SIZE: int = Field(
        default=10,
        ge=1,
        le=100,
    )

    POSTGRES_API_MAX_OVERFLOW: int = Field(
        default=5,
        ge=0,
        le=100,
    )

    # Execution Control Plane.
    POSTGRES_EXECUTION_PASSWORD: SecretStr | None = None

    POSTGRES_EXECUTION_POOL_SIZE: int = Field(
        default=10,
        ge=1,
        le=100,
    )

    POSTGRES_EXECUTION_MAX_OVERFLOW: int = Field(
        default=5,
        ge=0,
        le=100,
    )

    # Maintenance.
    POSTGRES_MAINTENANCE_PASSWORD: SecretStr | None = None

    POSTGRES_MAINTENANCE_POOL_SIZE: int = Field(
        default=3,
        ge=1,
        le=20,
    )

    POSTGRES_MAINTENANCE_MAX_OVERFLOW: int = Field(
        default=2,
        ge=0,
        le=20,
    )

    # Общий бюджет потенциальных подключений.
    POSTGRES_RUNTIME_CONNECTION_BUDGET: int = Field(
        default=40,
        ge=3,
        le=500,
    )

    POSTGRES_RUNTIME_POOL_TIMEOUT_SECONDS: float = Field(
        default=5.0,
        gt=0,
        le=60,
    )

    POSTGRES_RUNTIME_POOL_RECYCLE_SECONDS: int = Field(
        default=1800,
        ge=60,
        le=86400,
    )

    POSTGRES_DURABLE_ADMISSION_ENABLED: bool = False

    # Transactional Claim.
    POSTGRES_CLAIM_ENABLED: bool = False

    # Transactional Finalization.
    POSTGRES_FINALIZATION_ENABLED: bool = False

    POSTGRES_FINALIZATION_PASSWORD: SecretStr | None = None

    POSTGRES_FINALIZATION_POOL_SIZE: int = Field(
        default=3,
        ge=1,
        le=20,
    )

    POSTGRES_FINALIZATION_MAX_OVERFLOW: int = Field(
        default=2,
        ge=0,
        le=20,
    )

    POSTGRES_FINALIZATION_RECEIPT_RETENTION_SECONDS: int = Field(
        default=86400,
        ge=3600,
        le=604800,
    )

    POSTGRES_FINALIZATION_RESULT_RETENTION_DAYS: int = Field(
        default=30,
        ge=1,
        le=365,
    )

    # Internal Execution API.
    POSTGRES_EXECUTION_ENABLED: bool = False

    POSTGRES_CLAIM_PASSWORD: SecretStr | None = None

    POSTGRES_CLAIM_POOL_SIZE: int = Field(
        default=3,
        ge=1,
        le=20,
    )

    POSTGRES_CLAIM_MAX_OVERFLOW: int = Field(
        default=2,
        ge=0,
        le=20,
    )

    POSTGRES_CANCELLATION_ENABLED: bool = False

    @property
    def runtime_max_connections(self) -> int:
        """Возвращает суммарную ёмкость runtime-пулов."""
        base_connections = (
            self.POSTGRES_API_POOL_SIZE
            + self.POSTGRES_API_MAX_OVERFLOW
            + self.POSTGRES_EXECUTION_POOL_SIZE
            + self.POSTGRES_EXECUTION_MAX_OVERFLOW
            + self.POSTGRES_MAINTENANCE_POOL_SIZE
            + self.POSTGRES_MAINTENANCE_MAX_OVERFLOW
        )

        if self.POSTGRES_CLAIM_ENABLED:
            base_connections += (
                self.POSTGRES_CLAIM_POOL_SIZE + self.POSTGRES_CLAIM_MAX_OVERFLOW
            )

        if self.POSTGRES_FINALIZATION_ENABLED:
            base_connections += (
                self.POSTGRES_FINALIZATION_POOL_SIZE
                + self.POSTGRES_FINALIZATION_MAX_OVERFLOW
            )

        return base_connections

    @model_validator(mode="after")
    def validate_runtime_settings(self) -> Self:
        """Проверяет бюджет и переданные credentials."""
        if self.runtime_max_connections > self.POSTGRES_RUNTIME_CONNECTION_BUDGET:
            raise ValueError("PostgreSQL runtime connection budget exceeded")

        if (
            self.POSTGRES_DURABLE_ADMISSION_ENABLED
            and not self.POSTGRES_RUNTIME_ENABLED
        ):
            raise ValueError("Durable admission requires PostgreSQL runtime security")

        if self.POSTGRES_CLAIM_ENABLED:
            if not self.POSTGRES_RUNTIME_ENABLED:
                raise ValueError("Claim requires PostgreSQL runtime security")

            if self.POSTGRES_CLAIM_PASSWORD is None:
                raise ValueError("Claim database password is required")

        if self.POSTGRES_FINALIZATION_ENABLED:
            if not self.POSTGRES_RUNTIME_ENABLED:
                raise ValueError(
                    "Finalization requires PostgreSQL runtime security",
                )

            if self.POSTGRES_FINALIZATION_PASSWORD is None:
                raise ValueError(
                    "Finalization database password is required",
                )

        for password in (
            self.POSTGRES_API_PASSWORD,
            self.POSTGRES_EXECUTION_PASSWORD,
            self.POSTGRES_MAINTENANCE_PASSWORD,
            self.POSTGRES_CLAIM_PASSWORD,
            self.POSTGRES_FINALIZATION_PASSWORD,
        ):
            if password is not None and not password.get_secret_value().strip():
                raise ValueError("PostgreSQL runtime password cannot be empty")

        if self.POSTGRES_EXECUTION_ENABLED:
            if not self.POSTGRES_RUNTIME_ENABLED:
                raise ValueError(
                    "Execution requires PostgreSQL runtime security",
                )

            if not self.POSTGRES_CLAIM_ENABLED:
                raise ValueError(
                    "Execution requires PostgreSQL Claim",
                )

            if self.POSTGRES_EXECUTION_PASSWORD is None:
                raise ValueError(
                    "Execution database password is required",
                )

        return self
