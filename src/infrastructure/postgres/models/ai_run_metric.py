import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Text,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastructure.postgres.base import Base

TZ = TIMESTAMP(timezone=True)


class AiRunMetric(Base):
    """Хранит аналитические метрики и происхождение данных."""

    __tablename__ = "ai_run_metrics"

    __table_args__ = (
        CheckConstraint(
            """
            length(btrim(metric_id)) BETWEEN 1 AND 128
            AND length(btrim(name)) BETWEEN 1 AND 128
            AND length(btrim(unit)) BETWEEN 1 AND 64
            AND length(btrim(app_id)) BETWEEN 1 AND 512
            """,
            name="identifiers_valid",
        ),
        CheckConstraint(
            """
            length(value_decimal) BETWEEN 1 AND 128
            AND value_decimal ~
                '^-?(0|[1-9][0-9]*)([.][0-9]+)?$'
            """,
            name="decimal_valid",
        ),
        CheckConstraint(
            """
            (country IS NULL OR country ~ '^[a-z]{2}$')
            AND (
                language IS NULL
                OR length(btrim(language)) BETWEEN 1 AND 35
            )
            """,
            name="locale_valid",
        ),
        CheckConstraint(
            """
            (
                date_from IS NULL
                AND date_to IS NULL
            )
            OR
            (
                date_from IS NOT NULL
                AND date_to IS NOT NULL
                AND date_from <= date_to
            )
            """,
            name="period_valid",
        ),
        CheckConstraint(
            """
            length(btrim(source_rpc)) BETWEEN 1 AND 128
            AND length(btrim(data_version)) BETWEEN 1 AND 256
            AND (
                snapshot_id IS NULL
                OR length(btrim(snapshot_id)) BETWEEN 1 AND 256
            )
            """,
            name="provenance_valid",
        ),
        Index(
            "ai_run_metrics_app_idx",
            "run_id",
            "app_id",
            "name",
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

    metric_id: Mapped[str] = mapped_column(
        Text,
        primary_key=True,
    )

    name: Mapped[str] = mapped_column(Text)

    value_decimal: Mapped[str] = mapped_column(Text)

    unit: Mapped[str] = mapped_column(Text)

    app_id: Mapped[str] = mapped_column(Text)

    country: Mapped[str | None] = mapped_column(Text)

    language: Mapped[str | None] = mapped_column(Text)

    date_from: Mapped[date | None] = mapped_column(Date)

    date_to: Mapped[date | None] = mapped_column(Date)

    source_rpc: Mapped[str] = mapped_column(Text)

    data_version: Mapped[str] = mapped_column(Text)

    snapshot_id: Mapped[str | None] = mapped_column(Text)

    observed_at: Mapped[datetime] = mapped_column(TZ)
