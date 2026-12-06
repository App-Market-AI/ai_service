from pathlib import Path
from typing import Self

from pydantic import BaseModel, Field, model_validator


class SecuritySettings(BaseModel):
    """Настройки аутентификации микросервисов."""

    SERVICE_AUTH_ENABLED: bool = False

    SERVICE_AUTH_AUDIENCE: str = Field(
        default="ai_service",
        min_length=1,
        max_length=128,
    )

    SERVICE_AUTH_MAX_TOKEN_LIFETIME_SECONDS: int = Field(
        default=60,
        ge=10,
        le=300,
    )

    SERVICE_AUTH_CLOCK_SKEW_SECONDS: int = Field(
        default=5,
        ge=0,
        le=15,
    )

    SERVICE_AUTH_MAX_TOKEN_LENGTH: int = Field(
        default=4096,
        ge=512,
        le=8192,
    )

    SERVICE_AUTH_TRUSTED_KEYS_PATH: Path | None = None

    GRPC_TLS_ENABLED: bool = False

    GRPC_TLS_CERTIFICATE_PATH: Path | None = None

    GRPC_TLS_PRIVATE_KEY_PATH: Path | None = None

    @model_validator(mode="after")
    def validate_security_settings(self) -> Self:
        """Проверяет согласованность настроек безопасности."""
        if self.SERVICE_AUTH_ENABLED:
            if self.SERVICE_AUTH_TRUSTED_KEYS_PATH is None:
                raise ValueError("Trusted service keys are required")

            if not self.GRPC_TLS_ENABLED:
                raise ValueError("Service authentication requires gRPC TLS")

        if self.GRPC_TLS_ENABLED:
            if self.GRPC_TLS_CERTIFICATE_PATH is None:
                raise ValueError("gRPC TLS certificate is required")

            if self.GRPC_TLS_PRIVATE_KEY_PATH is None:
                raise ValueError("gRPC TLS private key is required")

        if (
            self.SERVICE_AUTH_CLOCK_SKEW_SECONDS
            >= self.SERVICE_AUTH_MAX_TOKEN_LIFETIME_SECONDS
        ):
            raise ValueError("Service token clock skew must be lower than lifetime")

        return self
