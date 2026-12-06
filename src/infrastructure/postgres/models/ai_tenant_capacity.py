from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    and_,
    column,
    literal,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.elements import ColumnElement

from src.infrastructure.postgres.base import Base


def scheduler_index_predicate() -> ColumnElement[bool]:
    """Формирует условие доступности tenant для Scheduler."""
    return and_(
        column("pending_runs", Integer()) > 0,
        column("active_runs", Integer()) < column("max_active", Integer()),
    )


class AiTenantCapacity(Base):
    """Управляет доступными ресурсами отдельного tenant."""

    __tablename__ = "ai_tenant_capacity"

    __table_args__ = (
        CheckConstraint(
            "tenant_id > 0",
            name="tenant_positive",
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
            "weight BETWEEN 1 AND 10",
            name="weight_valid",
        ),
        CheckConstraint(
            """
            virtual_runtime >= 0
            AND virtual_runtime <> 'NaN'::numeric
            """,
            name="virtual_runtime_valid",
        ),
        Index(
            "ai_tenant_capacity_scheduler_idx",
            "virtual_runtime",
            "tenant_id",
            postgresql_where=scheduler_index_predicate(),
        ),
        Index(
            "ai_tenant_capacity_shard_idx",
            "shard_id",
        ),
        Index(
            "ai_tenant_capacity_shard_scheduler_idx",
            "shard_id",
            "virtual_runtime",
            "tenant_id",
            postgresql_where=scheduler_index_predicate(),
        ),
    )

    tenant_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=False,
    )

    shard_id: Mapped[int] = mapped_column(
        SmallInteger,
        ForeignKey(
            "ai_capacity_shard.shard_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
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

    admission_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=true(),
    )

    weight: Mapped[int] = mapped_column(
        Integer,
        server_default=literal(1),
    )

    virtual_runtime: Mapped[Decimal] = mapped_column(
        Numeric(28, 12),
        server_default=literal(0),
    )

    @property
    def outstanding_runs(self) -> int:
        """Возвращает количество незавершённых исследований."""
        return self.pending_runs + self.active_runs
