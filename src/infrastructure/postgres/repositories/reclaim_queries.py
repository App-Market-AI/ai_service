from typing import cast as type_cast

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    String,
    Table,
    bindparam,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import UUID

from src.domain.research import ResearchStatus
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.models.ai_run_event import (
    AiRunEvent,
)
from src.infrastructure.postgres.models.ai_run_lease import (
    AiRunLease,
)

run: Table = type_cast(
    Table,
    AiResearchRun.__table__,
)

lease: Table = type_cast(
    Table,
    AiRunLease.__table__,
)

event: Table = type_cast(
    Table,
    AiRunEvent.__table__,
)

# Поиск исследований с истёкшим владением.
FIND_EXPIRED_RUNNING = (
    select(
        run.c.run_id,
        run.c.tenant_id,
        run.c.fence,
        lease.c.lease_until,
    )
    .select_from(
        run.join(
            lease,
            lease.c.run_id == run.c.run_id,
        )
    )
    .where(
        run.c.status == ResearchStatus.RUNNING,
        run.c.cancel_requested.is_(False),
        run.c.deadline_at > func.clock_timestamp(),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer(),
        ),
        run.c.fence == lease.c.fence,
        lease.c.lease_until <= func.clock_timestamp(),
    )
    .order_by(
        lease.c.lease_until.asc(),
        run.c.run_id.asc(),
    )
    .limit(
        bindparam(
            "batch_size",
            type_=Integer(),
        )
    )
)


# Блокируем родительскую запись перед перехватом.
LOCK_EXPIRED_RUN = (
    select(
        run.c.run_id,
        run.c.tenant_id,
        run.c.user_id,
        run.c.status,
        run.c.attempt,
        run.c.fence,
        run.c.event_seq,
        run.c.deadline_at,
        run.c.cancel_requested,
        run.c.budget_spent_usd,
        run.c.budget_reserved_usd,
        run.c.budget_unknown_usd,
        run.c.tokens_in,
        run.c.tokens_out,
        run.c.tokens_reserved,
        run.c.tokens_unknown,
        run.c.llm_calls,
        run.c.llm_calls_reserved,
        run.c.llm_calls_unknown,
        run.c.tool_calls,
    )
    .where(
        run.c.run_id
        == bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
        run.c.tenant_id
        == bindparam(
            "target_tenant_id",
            type_=BigInteger(),
        ),
        run.c.status == ResearchStatus.RUNNING,
    )
    .with_for_update(
        of=run,
        skip_locked=True,
    )
)


# Блокируем текущее поколение Worker Lease.
LOCK_EXPIRED_LEASE = (
    select(
        lease.c.run_id,
        lease.c.worker_id,
        lease.c.fence,
        lease.c.heartbeat_at,
        lease.c.lease_until,
    )
    .where(
        lease.c.run_id
        == bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
        lease.c.fence
        == bindparam(
            "expected_fence",
            type_=BigInteger(),
        ),
    )
    .with_for_update(
        of=lease,
        skip_locked=True,
    )
)


# Получаем актуальное время после захвата блокировок.
GET_RECLAIM_DATABASE_TIME = select(
    func.clock_timestamp(),
)


# Создаём новое поколение выполнения исследования.
RECLAIM_LOCKED_RUN = (
    update(run)
    .where(
        run.c.run_id
        == bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
        run.c.tenant_id
        == bindparam(
            "target_tenant_id",
            type_=BigInteger(),
        ),
        run.c.status == ResearchStatus.RUNNING,
        run.c.cancel_requested.is_(False),
        run.c.deadline_at > func.clock_timestamp(),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer(),
        ),
        run.c.fence
        == bindparam(
            "expected_fence",
            type_=BigInteger(),
        ),
    )
    .values(
        attempt=run.c.attempt + 1,
        fence=run.c.fence + 1,
        event_seq=run.c.event_seq + 1,
    )
    .returning(
        run.c.run_id,
        run.c.tenant_id,
        run.c.user_id,
        run.c.attempt,
        run.c.fence,
        run.c.event_seq,
        run.c.deadline_at,
    )
)


# Передаём истёкшую Lease новому Worker.
REPLACE_EXPIRED_LEASE = (
    update(lease)
    .where(
        lease.c.run_id
        == bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
        lease.c.fence
        == bindparam(
            "expected_fence",
            type_=BigInteger(),
        ),
        lease.c.lease_until <= func.clock_timestamp(),
        bindparam(
            "next_lease_until",
            type_=DateTime(timezone=True),
        )
        > func.clock_timestamp(),
    )
    .values(
        worker_id=bindparam(
            "target_worker_id",
            type_=String(),
        ),
        fence=bindparam(
            "next_fence",
            type_=BigInteger(),
        ),
        heartbeat_at=bindparam(
            "database_now",
            type_=DateTime(timezone=True),
        ),
        lease_until=bindparam(
            "next_lease_until",
            type_=DateTime(timezone=True),
        ),
    )
    .returning(
        lease.c.run_id,
        lease.c.worker_id,
        lease.c.fence,
        lease.c.lease_until,
    )
)

# Проверка наличия Recovery State
HAS_RECLAIM_RECOVERY_STATE = select(
    func.public.ai_reclaim_has_recovery_state(
        bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
    ),
)

CREATE_RECLAIM_EVENT = insert(event).values(
    run_id=bindparam(
        "target_run_id",
        type_=UUID(as_uuid=True),
    ),
    seq=bindparam(
        "target_event_seq",
        type_=BigInteger(),
    ),
    type="run_reclaimed",
    payload=func.jsonb_build_object(
        "attempt",
        bindparam(
            "next_attempt",
            type_=Integer(),
        ),
        "fence",
        bindparam(
            "next_fence",
            type_=BigInteger(),
        ),
    ),
    created_at=bindparam(
        "database_now",
        type_=DateTime(timezone=True),
    ),
)
