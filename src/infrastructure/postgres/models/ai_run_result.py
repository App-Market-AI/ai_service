import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ForeignKey,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiRunResult(Base):
    """Итоговый ответ, usage, warnings. Пишется только в транзакции финализации."""

    __tablename__ = "ai_run_results"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_research_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    )

    answer: Mapped[dict[str, Any]] = mapped_column(JSONB)

    usage: Mapped[dict[str, Any]] = mapped_column(JSONB)

    warnings: Mapped[list[str]] = mapped_column(
        ARRAY(Text),
        server_default=text("'{}'"),
    )

    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
