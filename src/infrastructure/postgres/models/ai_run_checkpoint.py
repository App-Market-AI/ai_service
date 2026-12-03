import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ForeignKey,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiRunCheckpoint(Base):
    """[П] Состояние графа после каждого узла."""

    __tablename__ = "ai_run_checkpoints"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_research_runs.run_id", ondelete="CASCADE"),
        primary_key=True,
    )

    node: Mapped[str] = mapped_column(Text, primary_key=True)

    state: Mapped[dict[str, Any]] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
