from pydantic import BaseModel, Field, HttpUrl, SecretStr

from src.core.settings.enums import LLMProvider


class LLMSettings(BaseModel):
    """Настройки LLM Gateway и внешнего провайдера."""

    LLM_ENABLED: bool = False

    LLM_PROVIDER: LLMProvider = LLMProvider.OPENROUTER

    # OpenRouter.

    OPENROUTER_API_KEY: SecretStr | None = None

    OPENROUTER_BASE_URL: HttpUrl = HttpUrl("https://openrouter.ai/api/v1")

    # Модели.

    LLM_TRIAGE_MODEL: str | None = Field(
        default=None,
        min_length=1,
    )

    LLM_ANALYST_MODEL: str | None = Field(
        default=None,
        min_length=1,
    )

    LLM_SYNTHESIZER_MODEL: str | None = Field(
        default=None,
        min_length=1,
    )

    LLM_REVIEWER_MODEL: str | None = Field(
        default=None,
        min_length=1,
    )

    LLM_FALLBACK_MODEL: str | None = Field(
        default=None,
        min_length=1,
    )

    # Конкурентность и таймауты.

    LLM_MAX_CONCURRENCY: int = Field(
        default=10,
        ge=1,
    )

    LLM_CONNECT_TIMEOUT_SECONDS: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )

    LLM_REQUEST_TIMEOUT_SECONDS: float = Field(
        default=60.0,
        gt=0,
        allow_inf_nan=False,
    )

    LLM_RECONCILIATION_TIMEOUT_SECONDS: float = Field(
        default=90.0,
        gt=0,
        allow_inf_nan=False,
    )

    # Ограничения контекста.

    LLM_MAX_INPUT_TOKENS: int = Field(
        default=16_000,
        ge=1,
    )

    LLM_MAX_OUTPUT_TOKENS: int = Field(
        default=2_000,
        ge=1,
    )

    # Глобальные квоты провайдера.

    LLM_GLOBAL_RATE_LIMITER_ENABLED: bool = True

    LLM_RPM_LIMIT: int | None = Field(
        default=None,
        ge=1,
    )

    LLM_TPM_LIMIT: int | None = Field(
        default=None,
        ge=1,
    )

    # Retry и Fallback.

    LLM_MAX_RETRIES: int = Field(
        default=1,
        ge=0,
        le=1,
    )

    LLM_FALLBACK_ENABLED: bool = False

    LLM_STRUCTURED_OUTPUT_MAX_REPAIRS: int = Field(
        default=1,
        ge=0,
        le=1,
    )
