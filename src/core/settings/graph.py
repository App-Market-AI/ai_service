from pydantic import BaseModel, Field


class GraphSettings(BaseModel):
    """Настройки оркестрации аналитических исследований."""

    GRAPH_ENABLED: bool = False

    GRAPH_VERSION: str = Field(
        default="1",
        min_length=1,
    )

    GRAPH_STATE_SCHEMA_VERSION: int = Field(
        default=1,
        ge=1,
    )

    GRAPH_MAX_STEPS: int = Field(
        default=30,
        ge=1,
    )

    GRAPH_MAX_PARALLEL_BRANCHES: int = Field(
        default=3,
        ge=1,
    )

    GRAPH_MAX_REVISIONS: int = Field(
        default=1,
        ge=0,
        le=1,
    )

    GRAPH_MAX_APPS_PER_RESEARCH: int = Field(
        default=5,
        ge=1,
    )

    GRAPH_MIN_VERIFIED_REVIEWS: int = Field(
        default=3,
        ge=1,
    )

    GRAPH_MAX_EVIDENCE_PER_APP: int = Field(
        default=30,
        ge=1,
    )

    GRAPH_MAX_RAG_CONTEXT_TOKENS: int = Field(
        default=12_000,
        ge=1,
    )

    GRAPH_CHECKPOINT_ENABLED: bool = True
