from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import URL


class PostgresSettings(BaseModel):
    """Настройки PostgreSQL и пула соединений."""

    POSTGRES_HOST: str = Field(
        min_length=1,
    )

    POSTGRES_PORT: int = Field(
        default=5432,
        ge=1,
        le=65535,
    )

    POSTGRES_DB: str = Field(
        min_length=1,
    )

    POSTGRES_USER: str = Field(
        min_length=1,
    )

    POSTGRES_PASSWORD: SecretStr = Field(
        min_length=1,
    )

    # Настройки пула соединений.

    POSTGRES_POOL_SIZE: int = Field(
        default=10,
        ge=1,
    )

    POSTGRES_MAX_OVERFLOW: int = Field(
        default=10,
        ge=0,
    )

    POSTGRES_POOL_TIMEOUT: float = Field(
        default=30.0,
        gt=0,
        allow_inf_nan=False,
    )

    POSTGRES_POOL_RECYCLE: int = Field(
        default=1800,
        ge=-1,
    )

    POSTGRES_ECHO: bool = False

    # Таймауты подключения и выполнения запросов.

    POSTGRES_CONNECT_TIMEOUT: float = Field(
        default=10.0,
        gt=0,
        allow_inf_nan=False,
    )

    POSTGRES_COMMAND_TIMEOUT: float = Field(
        default=60.0,
        gt=0,
        allow_inf_nan=False,
    )

    POSTGRES_STATEMENT_TIMEOUT_MS: int = Field(
        default=2000,
        gt=0,
    )

    POSTGRES_LOCK_TIMEOUT_MS: int = Field(
        default=500,
        gt=0,
    )

    POSTGRES_TRANSACTION_MAX_RETRIES: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    POSTGRES_HEALTH_TIMEOUT_SECONDS: float = Field(
        default=2.0,
        gt=0,
        allow_inf_nan=False,
    )

    POSTGRES_STARTUP_TIMEOUT_SECONDS: float = Field(
        default=15.0,
        gt=0,
        allow_inf_nan=False,
    )

    @property
    def postgres_url(self) -> URL:
        """Формирует SQLAlchemy URL для подключения к PostgreSQL."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD.get_secret_value(),
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        )

    @property
    def postgres_max_connections(self) -> int:
        """Возвращает максимальный размер пула соединений."""
        return self.POSTGRES_POOL_SIZE + self.POSTGRES_MAX_OVERFLOW
