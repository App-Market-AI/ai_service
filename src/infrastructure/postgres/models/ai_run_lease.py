from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base


class AiRunLease(Base):
    """Хранит текущее владение исследованием со стороны Worker."""

    __tablename__ = "ai_run_leases"

    __table_args__ = (
        CheckConstraint(
            "fence > 0",
            name="fence_positive",
        ),
        CheckConstraint(
            """
            char_length(worker_id) BETWEEN 1 AND 128
            AND char_length(btrim(worker_id)) > 0
            """,
            name="worker_id_valid",
        ),
        CheckConstraint(
            "heartbeat_at < lease_until",
            name="heartbeat_before_expiration",
        ),
        Index(
            "ai_run_leases_expiration_idx",
            "lease_until",
            "run_id",
        ),
        {
            "postgresql_with": {
                "fillfactor": "70",
            },
        },
    )

    run_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey(
            "ai_research_runs.run_id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )

    worker_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    fence: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    lease_until: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
