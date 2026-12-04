import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import (
    BYTEA,
    JSONB,
    TIMESTAMP,
    UUID,
)
from sqlalchemy.dialects.postgresql import ENUM as PgEnum
from sqlalchemy.orm import Mapped, mapped_column

from src.domain.research import ResearchStatus
from src.infrastructure.postgres.base import Base

run_status_enum = PgEnum(
    ResearchStatus,
    name="run_status",
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
)

TZ = TIMESTAMP(timezone=True)


class AiResearchRun(Base):
    """Хранит состояние, параметры и бюджет исследования."""

    __tablename__ = "ai_research_runs"

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "request_id",
        ),
        # Identity и идемпотентность.
        CheckConstraint(
            "tenant_id > 0 AND user_id > 0",
            name="identity_positive",
        ),
        CheckConstraint(
            "octet_length(payload_hash) = 32",
            name="payload_hash_length",
        ),
        CheckConstraint(
            """
            run_id <> '00000000-0000-0000-0000-000000000000'::uuid
            AND request_id <> '00000000-0000-0000-0000-000000000000'::uuid
            """,
            name="uuid_not_nil",
        ),
        CheckConstraint(
            """
            jsonb_typeof(request) = 'object'
            AND jsonb_typeof(identity_snapshot) = 'object'
            AND jsonb_typeof(effective_limits) = 'object'
            """,
            name="json_objects",
        ),
        # Версии.
        CheckConstraint(
            """
            payload_schema_version > 0
            AND state_schema_version > 0
            AND length(btrim(graph_version)) > 0
            AND length(btrim(model_policy_version)) > 0
            """,
            name="versions_valid",
        ),
        # Попытки и fencing.
        CheckConstraint(
            """
            attempt >= 0
            AND fence >= 0
            AND attempt = fence
            AND event_seq >= 0
            """,
            name="counters_valid",
        ),
        # Lease может принадлежать только RUNNING.
        CheckConstraint(
            """
            (
                status = 'running'
                AND worker_id IS NOT NULL
                AND length(btrim(worker_id)) BETWEEN 1 AND 128
                AND lease_until IS NOT NULL
                AND lease_until <= deadline_at
                AND started_at IS NOT NULL
                AND attempt > 0
            )
            OR
            (
                status <> 'running'
                AND worker_id IS NULL
                AND lease_until IS NULL
            )
            """,
            name="lease_consistency",
        ),
        # Отмена исследования.
        CheckConstraint(
            "cancel_requested = (cancel_requested_at IS NOT NULL)",
            name="cancel_consistency",
        ),
        # Терминальные состояния.
        CheckConstraint(
            """
            (
                status IN ('succeeded', 'failed', 'cancelled')
                AND finished_at IS NOT NULL
                AND expires_at IS NOT NULL
            )
            OR
            (
                status IN ('accepted', 'running')
                AND finished_at IS NULL
                AND expires_at IS NULL
            )
            """,
            name="terminal_timestamps",
        ),
        # Result kind и error code.
        CheckConstraint(
            """
            (
                status = 'succeeded'
                AND result_kind IS NOT NULL
                AND result_kind IN (
                    'full',
                    'partial',
                    'no_data',
                    'out_of_scope',
                    'clarify'
                )
                AND error_code IS NULL
            )
            OR
            (
                status = 'failed'
                AND result_kind IS NULL
                AND error_code IS NOT NULL
                AND length(btrim(error_code)) > 0
            )
            OR
            (
                status IN ('accepted', 'running', 'cancelled')
                AND result_kind IS NULL
                AND error_code IS NULL
            )
            """,
            name="result_consistency",
        ),
        # Временные инварианты.
        CheckConstraint(
            """
            deadline_at > created_at
            AND available_at >= created_at
            AND (
                started_at IS NULL
                OR started_at >= created_at
            )
            AND (
                finished_at IS NULL
                OR finished_at >= created_at
            )
            AND (
                started_at IS NULL
                OR finished_at IS NULL
                OR finished_at >= started_at
            )
            AND (
                cancel_requested_at IS NULL
                OR cancel_requested_at >= created_at
            )
            AND (
                expires_at IS NULL
                OR expires_at >= finished_at
            )
            """,
            name="timestamps_valid",
        ),
        # Финансовые значения.
        CheckConstraint(
            """
            budget_limit_usd >= 0
            AND budget_reserved_usd >= 0
            AND budget_spent_usd >= 0
            AND budget_unknown_usd >= 0
            AND budget_limit_usd <> 'NaN'::numeric
            AND budget_reserved_usd <> 'NaN'::numeric
            AND budget_spent_usd <> 'NaN'::numeric
            AND budget_unknown_usd <> 'NaN'::numeric
            """,
            name="money_non_negative",
        ),
        # Ресурсные счётчики.
        CheckConstraint(
            """
            max_total_tokens >= 0
            AND tokens_in >= 0
            AND tokens_out >= 0
            AND tokens_reserved >= 0
            AND tokens_unknown >= 0
            AND max_llm_calls >= 0
            AND llm_calls >= 0
            AND llm_calls_reserved >= 0
            AND llm_calls_unknown >= 0
            AND max_tool_calls >= 0
            AND tool_calls >= 0
            AND usage_version >= 1
            """,
            name="resources_non_negative",
        ),
        # Превышение лимитов можно сохранить только
        # при явно установленном признаке overrun.
        CheckConstraint(
            """
            budget_overrun
            OR (
                budget_spent_usd
                    + budget_reserved_usd
                    + budget_unknown_usd <= budget_limit_usd
                AND tokens_in::numeric
                    + tokens_out
                    + tokens_reserved
                    + tokens_unknown <= max_total_tokens
                AND llm_calls::bigint
                    + llm_calls_reserved
                    + llm_calls_unknown <= max_llm_calls
                AND tool_calls <= max_tool_calls
            )
            """,
            name="budget_consistency",
        ),
        # Очередь принятых исследований.
        Index(
            "ai_runs_queue_idx",
            "tenant_id",
            "available_at",
            "created_at",
            "run_id",
            postgresql_where=text("status = 'accepted'"),
        ),
        # Поиск истёкших lease.
        Index(
            "ai_runs_lease_idx",
            "lease_until",
            "run_id",
            postgresql_where=text("status = 'running'"),
        ),
        # Поиск исследований с истёкшим deadline.
        Index(
            "ai_runs_deadline_idx",
            "deadline_at",
            "run_id",
            postgresql_where=text("status IN ('accepted', 'running')"),
        ),
        # Поиск исследований для retention cleanup.
        Index(
            "ai_runs_expiration_idx",
            "expires_at",
            "run_id",
            postgresql_where=text("status IN ('succeeded', 'failed', 'cancelled')"),
        ),
        # История исследований tenant.
        Index(
            "ai_runs_tenant_idx",
            "tenant_id",
            text("created_at DESC"),
        ),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    tenant_id: Mapped[int] = mapped_column(BigInteger)

    user_id: Mapped[int] = mapped_column(BigInteger)

    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
    )

    payload_hash: Mapped[bytes] = mapped_column(BYTEA)

    payload_schema_version: Mapped[int] = mapped_column(
        BigInteger,
    )

    request: Mapped[dict[str, Any]] = mapped_column(JSONB)

    identity_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
    )

    effective_limits: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
    )

    status: Mapped[ResearchStatus] = mapped_column(
        run_status_enum,
        server_default=text("'accepted'"),
    )

    result_kind: Mapped[str | None] = mapped_column(Text)

    error_code: Mapped[str | None] = mapped_column(Text)

    cancel_requested: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
    )

    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        TZ,
    )

    current_node: Mapped[str | None] = mapped_column(Text)

    event_seq: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("0"),
    )

    attempt: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    fence: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("0"),
    )

    worker_id: Mapped[str | None] = mapped_column(Text)

    lease_until: Mapped[datetime | None] = mapped_column(TZ)

    graph_version: Mapped[str] = mapped_column(Text)

    state_schema_version: Mapped[int] = mapped_column(
        BigInteger,
    )

    model_policy_version: Mapped[str] = mapped_column(Text)

    budget_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 9),
    )

    budget_reserved_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 9),
        server_default=text("0"),
    )

    budget_spent_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 9),
        server_default=text("0"),
    )

    budget_unknown_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 9),
        server_default=text("0"),
    )

    max_total_tokens: Mapped[int] = mapped_column(BigInteger)

    tokens_in: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("0"),
    )

    tokens_out: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("0"),
    )

    tokens_reserved: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("0"),
    )

    tokens_unknown: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("0"),
    )

    max_llm_calls: Mapped[int] = mapped_column(Integer)

    llm_calls: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    llm_calls_reserved: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    llm_calls_unknown: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    max_tool_calls: Mapped[int] = mapped_column(Integer)

    tool_calls: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
    )

    budget_overrun: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
    )

    usage_estimated: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
    )

    usage_version: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("1"),
    )

    created_at: Mapped[datetime] = mapped_column(
        TZ,
        server_default=func.now(),
    )

    available_at: Mapped[datetime] = mapped_column(
        TZ,
        server_default=func.now(),
    )

    deadline_at: Mapped[datetime] = mapped_column(TZ)

    started_at: Mapped[datetime | None] = mapped_column(TZ)

    finished_at: Mapped[datetime | None] = mapped_column(TZ)

    expires_at: Mapped[datetime | None] = mapped_column(TZ)
