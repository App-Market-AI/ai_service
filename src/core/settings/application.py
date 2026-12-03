from pydantic import BaseModel, Field

from src.core.settings.enums import (
    AppEnvironment,
    ProcessRole,
)


class ApplicationSettings(BaseModel):
    """Общие настройки приложения."""

    APP_NAME: str = Field(
        default="ai-service",
        min_length=1,
    )

    APP_VERSION: str = Field(
        default="0.1.0",
        min_length=1,
    )

    APP_ENV: AppEnvironment = AppEnvironment.DEVELOPMENT

    APP_ROLE: ProcessRole = ProcessRole.API

    APP_DEBUG: bool = False

    APP_INSTANCE_ID: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
    )
