from pydantic import BaseModel, Field


class AnalyticsSettings(BaseModel):
    """Настройки интеграции с Analytics Service."""

    ANALYTICS_CLIENT_ENABLED: bool = False

    ANALYTICS_GRPC_TARGET: str = Field(
        default="localhost:40000",
        min_length=1,
    )

    ANALYTICS_CONNECT_TIMEOUT_SECONDS: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )

    ANALYTICS_RPC_TIMEOUT_SECONDS: float = Field(
        default=3.0,
        gt=0,
        allow_inf_nan=False,
    )

    ANALYTICS_MAX_RETRIES: int = Field(
        default=1,
        ge=0,
        le=1,
    )

    ANALYTICS_RETRY_MIN_BACKOFF_SECONDS: float = Field(
        default=0.1,
        ge=0,
        allow_inf_nan=False,
    )

    ANALYTICS_RETRY_MAX_BACKOFF_SECONDS: float = Field(
        default=0.3,
        ge=0,
        allow_inf_nan=False,
    )

    ANALYTICS_MAX_CONCURRENCY: int = Field(
        default=20,
        ge=1,
    )

    # Circuit Breaker.

    ANALYTICS_BREAKER_ENABLED: bool = True

    ANALYTICS_BREAKER_WINDOW_SIZE: int = Field(
        default=20,
        ge=1,
    )

    ANALYTICS_BREAKER_MIN_REQUESTS: int = Field(
        default=10,
        ge=1,
    )

    ANALYTICS_BREAKER_FAILURE_THRESHOLD: float = Field(
        default=0.5,
        gt=0,
        le=1,
        allow_inf_nan=False,
    )

    ANALYTICS_BREAKER_OPEN_SECONDS: float = Field(
        default=15.0,
        gt=0,
        allow_inf_nan=False,
    )

    ANALYTICS_BREAKER_HALF_OPEN_MAX_CALLS: int = Field(
        default=1,
        ge=1,
    )

    # Redis Cache.

    ANALYTICS_CACHE_ENABLED: bool = True

    ANALYTICS_CACHE_SEARCH_APPS_TTL: int = Field(
        default=300,
        ge=1,
    )

    ANALYTICS_CACHE_APP_DETAILS_TTL: int = Field(
        default=300,
        ge=1,
    )

    ANALYTICS_CACHE_CATEGORY_TTL: int = Field(
        default=300,
        ge=1,
    )

    ANALYTICS_CACHE_COMPETITORS_TTL: int = Field(
        default=60,
        ge=1,
    )

    ANALYTICS_CACHE_SUMMARY_TTL: int = Field(
        default=60,
        ge=1,
    )

    ANALYTICS_CACHE_TREND_TTL: int = Field(
        default=60,
        ge=1,
    )

    ANALYTICS_CACHE_SEMANTIC_SEARCH_TTL: int = Field(
        default=30,
        ge=1,
    )

    # Evidence.

    ANALYTICS_SEMANTIC_SEARCH_TOP_K: int = Field(
        default=30,
        ge=1,
        le=100,
    )

    ANALYTICS_VERIFY_BATCH_SIZE: int = Field(
        default=50,
        ge=1,
        le=50,
    )
