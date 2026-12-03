from pydantic import BaseModel, Field, HttpUrl, SecretStr


class ObservabilitySettings(BaseModel):
    """Настройки метрик и распределённой трассировки."""

    # Prometheus.

    METRICS_ENABLED: bool = False

    METRICS_HOST: str = Field(
        default="0.0.0.0",
        min_length=1,
    )

    METRICS_PORT: int = Field(
        default=9103,
        ge=1,
        le=65535,
    )

    # OpenTelemetry.

    OTEL_ENABLED: bool = False

    OTEL_SERVICE_NAME: str = Field(
        default="ai-service",
        min_length=1,
    )

    OTEL_EXPORTER_OTLP_ENDPOINT: HttpUrl | None = None

    OTEL_TRACE_SAMPLE_RATE: float = Field(
        default=0.1,
        ge=0,
        le=1,
        allow_inf_nan=False,
    )

    # LangSmith.

    LANGSMITH_TRACING: bool = False

    LANGSMITH_API_KEY: SecretStr | None = None

    LANGSMITH_PROJECT: str = Field(
        default="appmarket-ai",
        min_length=1,
    )

    LANGSMITH_TRACE_INPUTS: bool = False

    LANGSMITH_TRACE_OUTPUTS: bool = False
