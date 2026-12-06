from sqlalchemy import (
    CheckConstraint,
    Integer,
    literal,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base


class AiCapacityTopology(Base):
    """Хранит постоянную конфигурацию глобальной ёмкости."""

    __tablename__ = "ai_capacity_topology"

    __table_args__ = (
        CheckConstraint(
            "singleton_id = 1",
            name="singleton_valid",
        ),
        CheckConstraint(
            "shard_count BETWEEN 1 AND 32768",
            name="shard_count_valid",
        ),
        CheckConstraint(
            """
            max_active >= shard_count
            AND max_pending_admission >= shard_count
            AND max_outstanding >= shard_count
            AND max_active <= max_outstanding
            AND max_pending_admission <= max_outstanding
            """,
            name="limits_valid",
        ),
    )

    singleton_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
        server_default=literal(1),
    )

    shard_count: Mapped[int] = mapped_column(
        Integer,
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
