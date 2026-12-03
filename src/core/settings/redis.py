from pydantic import BaseModel, Field, SecretStr


class RedisSettings(BaseModel):
    """Настройки Redis и пула подключений."""

    REDIS_HOST: str = Field(
        default="localhost",
        min_length=1,
    )

    REDIS_PORT: int = Field(
        default=6379,
        ge=1,
        le=65535,
    )

    REDIS_DB: int = Field(
        default=0,
        ge=0,
    )

    REDIS_PASSWORD: SecretStr | None = None

    REDIS_MAX_CONNECTIONS: int = Field(
        default=50,
        ge=1,
    )

    REDIS_CONNECT_TIMEOUT: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )

    REDIS_SOCKET_TIMEOUT: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )

    REDIS_HEALTH_CHECK_INTERVAL: int = Field(
        default=30,
        ge=0,
    )

    REDIS_CACHE_TIMEOUT_SECONDS: float = Field(
        default=0.05,
        gt=0,
        allow_inf_nan=False,
    )

    REDIS_KEY_PREFIX: str = Field(
        default="appmarket:ai",
        min_length=1,
    )

    REDIS_STARTUP_TIMEOUT_SECONDS: float = Field(
        default=10.0,
        gt=0,
        allow_inf_nan=False,
    )

    REDIS_HEALTH_TIMEOUT_SECONDS: float = Field(
        default=2.0,
        gt=0,
        allow_inf_nan=False,
    )
