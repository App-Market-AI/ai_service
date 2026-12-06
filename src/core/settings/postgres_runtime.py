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

    @property
    def runtime_max_connections(self) -> int:
        """Возвращает суммарную ёмкость runtime-пулов."""
        return (
            self.POSTGRES_API_POOL_SIZE
            + self.POSTGRES_API_MAX_OVERFLOW
            + self.POSTGRES_EXECUTION_POOL_SIZE
            + self.POSTGRES_EXECUTION_MAX_OVERFLOW
            + self.POSTGRES_MAINTENANCE_POOL_SIZE
            + self.POSTGRES_MAINTENANCE_MAX_OVERFLOW
        )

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

        for password in (
            self.POSTGRES_API_PASSWORD,
            self.POSTGRES_EXECUTION_PASSWORD,
            self.POSTGRES_MAINTENANCE_PASSWORD,
        ):
            if password is not None and not password.get_secret_value().strip():
                raise ValueError("PostgreSQL runtime password cannot be empty")

        return self
