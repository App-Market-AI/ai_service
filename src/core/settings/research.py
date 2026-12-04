from decimal import Decimal

from pydantic import BaseModel, Field


class ResearchSettings(BaseModel):
    """Настройки жизненного цикла и лимитов исследований."""

    RESEARCH_MAX_QUERY_LENGTH: int = Field(
        default=10_000,
        ge=1,
    )

    DEFAULT_RUN_DEADLINE_SECONDS: int = Field(
        default=120,
        ge=1,
    )

    MAX_RUN_DEADLINE_SECONDS: int = Field(
        default=300,
        ge=1,
    )

    DEFAULT_RUN_MAX_COST_USD: Decimal = Field(
        default=Decimal("0.05"),
        ge=0,
        allow_inf_nan=False,
    )

    MAX_RUN_COST_USD: Decimal = Field(
        default=Decimal("0.10"),
        ge=0,
        allow_inf_nan=False,
    )

    DEFAULT_RUN_MAX_LLM_CALLS: int = Field(
        default=10,
        ge=0,
    )

    MAX_RUN_LLM_CALLS: int = Field(
        default=20,
        ge=0,
    )

    DEFAULT_RUN_MAX_TOOL_CALLS: int = Field(
        default=20,
        ge=0,
    )

    MAX_RUN_TOOL_CALLS: int = Field(
        default=50,
        ge=0,
    )

    DEFAULT_RUN_MAX_TOTAL_TOKENS: int = Field(
        default=50_000,
        ge=0,
        le=2**63 - 1,
    )

    MAX_RUN_TOTAL_TOKENS: int = Field(
        default=100_000,
        ge=0,
        le=2**63 - 1,
    )

    REQUIRE_EXPLICIT_RUN_BUDGET: bool = True


class RetentionSettings(BaseModel):
    """Настройки хранения завершённых исследований."""

    RESEARCH_RETENTION_DAYS: int = Field(
        default=30,
        ge=1,
    )

    RETENTION_ENABLED: bool = False

    RETENTION_BATCH_SIZE: int = Field(
        default=500,
        ge=1,
        le=10_000,
    )

    RETENTION_INTERVAL_SECONDS: int = Field(
        default=3600,
        ge=1,
    )
