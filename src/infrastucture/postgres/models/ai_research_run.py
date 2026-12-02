import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import BYTEA, JSONB, TIMESTAMP, UUID
from sqlalchemy.dialects.postgresql import ENUM as PgEnum
from sqlalchemy.orm import Mapped, mapped_column

from src.infrastucture.postgres.base import Base
from src.infrastucture.postgres.enums.run_status import RunStatus

run_status_enum = PgEnum(
    RunStatus,
    name="run_status",
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
)

TZ = TIMESTAMP(timezone=True)


class AiResearchRun(Base):
    """Источник истины о run: статус, lease, fence, дедлайн, бюджет, запрос."""

    __tablename__ = "ai_research_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "request_id"),
        Index(
            "ai_runs_queue_idx",
            "created_at",
            postgresql_where=text("status = 'accepted'"),
        ),
        Index(
            "ai_runs_lease_idx",
            "lease_until",
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            "ai_runs_deadline_idx",
            "deadline_at",
            postgresql_where=text("status IN ('accepted','running')"),
        ),
        Index("ai_runs_tenant_idx", "tenant_id", text("created_at DESC")),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))

    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))

    payload_hash: Mapped[bytes] = mapped_column(BYTEA)

    request: Mapped[dict[str, Any]] = mapped_column(JSONB)

    identity_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)

    status: Mapped[RunStatus] = mapped_column(
        run_status_enum,
        server_default=text("'accepted'"),
    )

    result_kind: Mapped[str | None] = mapped_column(Text)

    error_code: Mapped[str | None] = mapped_column(Text)

    attempt: Mapped[int] = mapped_column(Integer, server_default=text("0"))

    fence: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))

    worker_id: Mapped[str | None] = mapped_column(Text)

    lease_until: Mapped[datetime | None] = mapped_column(TZ)

    available_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())

    deadline_at: Mapped[datetime] = mapped_column(TZ)

    cancel_requested: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
    )

    event_seq: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))

    current_node: Mapped[str | None] = mapped_column(Text)

    budget_limit_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))

    budget_reserved_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6),
        server_default=text("0"),
    )

    budget_spent_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6),
        server_default=text("0"),
    )
    tool_calls: Mapped[int] = mapped_column(Integer, server_default=text("0"))

    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())

    started_at: Mapped[datetime | None] = mapped_column(TZ)

    finished_at: Mapped[datetime | None] = mapped_column(TZ)
