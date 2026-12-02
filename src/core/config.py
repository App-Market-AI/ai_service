from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class AppSettings(BaseSettings):
    """
    Settings Class
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # APP
    APP_NAME: str = "ai-service"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False

    # POSTGRES
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str
    POSTGRES_USER: str
    POSTGRES_PASSWORD: SecretStr

    # REDIS
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: SecretStr | None = None
    REDIS_MAX_CONNECTIONS: int = 50

    # GRPC
    GRPC_HOST: str = "0.0.0.0"
    GRPC_PORT: int = Field(default=40003, ge=40000, le=49999)
    GRPC_MAX_CONCURRENT_RPCS: int = Field(
        default=100,
        gt=0,
    )
    GRPC_MAX_SEND_MESSAGE_LENGTH: int = Field(
        default=16 * 1024 * 1024,
        gt=0,
    )
    GRPC_MAX_RECEIVE_MESSAGE_LENGTH: int = Field(
        default=16 * 1024 * 1024,
        gt=0,
    )
    GRPC_SHUTDOWN_GRACE: float = Field(
        default=10.0,
        ge=0,
    )
    GRPC_REFLECTION_ENABLED: bool = False

    # LOGS
    LOG_LEVEL: str = "INFO"
    LOG_DIR: str = "logs"
    LOG_FILENAME: str = "app.log"
    LOG_PER_PROCESS: bool = False
    LOG_QUEUE_SIZE: int = 100000
    LOG_BACKUP_DAYS: int = 14
    LOG_CONSOLE: bool = False

    @property
    def postgres_url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD.get_secret_value(),
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        )


settings = AppSettings()  # pyright: ignore[reportCallIssue]
