import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Text,
    cast,
    func,
    literal,
)
from sqlalchemy.dialects.postgresql import (
    JSONB,
    TIMESTAMP,
    UUID,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiRunEvent(Base):
    """Журнал событий для WatchRun."""

    __tablename__ = "ai_run_events"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "ai_research_runs.run_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )

    seq: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
    )

    type: Mapped[str] = mapped_column(Text)

    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=cast(
            literal("{}"),
            JSONB,
        ),
    )

    created_at: Mapped[datetime] = mapped_column(
        TZ,
        server_default=func.now(),
    )
