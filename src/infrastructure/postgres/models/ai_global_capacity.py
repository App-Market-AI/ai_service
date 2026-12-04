from sqlalchemy import (
    CheckConstraint,
    Integer,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base


class AiGlobalCapacity(Base):
    """Управляет глобальной ёмкостью AI Service."""

    __tablename__ = "ai_global_capacity"

    __table_args__ = (
        CheckConstraint(
            "singleton_id = 1",
            name="singleton_valid",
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
    )

    singleton_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
        server_default=text("1"),
    )

    pending_runs: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    active_runs: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    max_active: Mapped[int] = mapped_column(Integer)

    max_pending_admission: Mapped[int] = mapped_column(
        Integer,
    )

    max_outstanding: Mapped[int] = mapped_column(
        Integer,
    )

    @property
    def outstanding_runs(self) -> int:
        """Возвращает глобальное количество незавершённых Run."""
        return self.pending_runs + self.active_runs
