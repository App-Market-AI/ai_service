from enum import StrEnum

from pydantic import BaseModel, Field

from src.core.settings.enums import LogLevel


class LogOutput(StrEnum):
    """Способ вывода логов приложения."""

    STDOUT = "stdout"
    FILE = "file"
    BOTH = "both"


class LoggingSettings(BaseModel):
    """Настройки структурированного логирования."""

    LOG_LEVEL: LogLevel = LogLevel.INFO

    LOG_OUTPUT: LogOutput = LogOutput.STDOUT

    LOG_DIR: str = Field(
        default="logs",
        min_length=1,
    )

    LOG_FILENAME: str = Field(
        default="app.log",
        min_length=1,
    )

    LOG_PER_PROCESS: bool = False

    LOG_QUEUE_SIZE: int = Field(
        default=10_000,
        ge=1,
        le=100_000,
    )

    LOG_BACKUP_DAYS: int = Field(
        default=14,
        ge=0,
    )

    LOG_CONSOLE: bool = False

    LOG_JSON: bool = True

    LOG_REDACT_SECRETS: bool = True

    LOG_SHUTDOWN_TIMEOUT_SECONDS: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )
