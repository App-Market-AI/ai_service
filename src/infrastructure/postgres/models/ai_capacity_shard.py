from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Integer,
    Numeric,
    SmallInteger,
    literal,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base


class AiCapacityShard(Base):
    """Управляет доступной ёмкостью отдельного шарда."""

    __tablename__ = "ai_capacity_shard"

    __table_args__ = (
        CheckConstraint(
            "shard_id >= 0",
            name="shard_id_valid",
        ),
        CheckConstraint(
            """
            pending_runs >= 0
            AND active_runs >= 0
            """,
            name="counters_non_negative",
        ),
        CheckConstraint(
            """
            max_active > 0
            AND max_pending_admission > 0
            AND max_outstanding > 0
            AND max_active <= max_outstanding
            AND max_pending_admission <= max_outstanding
            """,
            name="limits_valid",
        ),
        CheckConstraint(
            "active_runs <= max_active",
            name="active_limit",
        ),
        CheckConstraint(
            """
            pending_runs::bigint + active_runs
                <= max_outstanding
            """,
            name="outstanding_limit",
        ),
        CheckConstraint(
            """
            scheduler_vruntime >= 0
            AND scheduler_vruntime <> 'NaN'::numeric
            """,
            name="scheduler_vruntime_valid",
        ),
    )

    shard_id: Mapped[int] = mapped_column(
        SmallInteger,
        primary_key=True,
        autoincrement=False,
    )

    pending_runs: Mapped[int] = mapped_column(
        Integer,
        server_default=literal(0),
    )

    active_runs: Mapped[int] = mapped_column(
        Integer,
        server_default=literal(0),
    )

    max_active: Mapped[int] = mapped_column(
        Integer,
    )

    max_pending_admission: Mapped[int] = mapped_column(
        Integer,
    )

    max_outstanding: Mapped[int] = mapped_column(
        Integer,
    )

    scheduler_vruntime: Mapped[Decimal] = mapped_column(
        Numeric(28, 12),
        nullable=False,
        server_default=literal(0),
    )

    @property
    def outstanding_runs(self) -> int:
        """Возвращает количество незавершённых исследований."""
        return self.pending_runs + self.active_runs
