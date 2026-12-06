import uuid
from datetime import datetime

from sqlalchemy import (
    REAL,
    ForeignKey,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import (
    TIMESTAMP,
    UUID,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiRunEvidence(Base):
    """Проверенные отзывы, на которые ссылается ответ."""

    __tablename__ = "ai_run_evidence"

    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "app_id",
            "review_id",
        ),
    )

    evidence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "ai_research_runs.run_id",
            ondelete="CASCADE",
        ),
    )

    app_id: Mapped[str] = mapped_column(Text)

    review_id: Mapped[str] = mapped_column(Text)

    version: Mapped[str] = mapped_column(Text)

    score: Mapped[float | None] = mapped_column(REAL)

    snippet: Mapped[str] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        TZ,
        server_default=func.now(),
    )
