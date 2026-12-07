import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Text,
    func,
    literal,
)
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    JSONB,
    TIMESTAMP,
    UUID,
    array,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiRunResult(Base):
    """Хранит итоговый результат и snapshot расходов исследования."""

    __tablename__ = "ai_run_results"

    __table_args__ = (
        CheckConstraint(
            """
            answer IS NULL
            OR jsonb_typeof(answer) = 'object'
            """,
            name="answer_object",
        ),
        CheckConstraint(
            "jsonb_typeof(usage) = 'object'",
            name="usage_object",
        ),
        CheckConstraint(
            "usage_version >= 1",
            name="usage_version_positive",
        ),
        CheckConstraint(
            "finalized_at >= created_at",
            name="finalized_at_valid",
        ),
        CheckConstraint(
            """
            result_schema_version IS NULL
            OR result_schema_version BETWEEN 1 AND 4294967295
            """,
            name="result_schema_version_valid",
        ),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "ai_research_runs.run_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )

    answer: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    result_schema_version: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
    )

    warnings: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        server_default=array([], type_=Text()),
    )

    usage_version: Mapped[int] = mapped_column(
        BigInteger,
        server_default=literal(1),
    )

    created_at: Mapped[datetime] = mapped_column(
        TZ,
        server_default=func.now(),
    )

    finalized_at: Mapped[datetime] = mapped_column(
        TZ,
        server_default=func.now(),
    )
