from typing import cast as type_cast

from sqlalchemy import (
    BigInteger,
    DateTime,
    String,
    Table,
    bindparam,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import UUID

from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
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


# Блокируем родительское исследование перед Worker Lease.
LOCK_HEARTBEAT_RUN = (
    select(
        run.c.run_id,
        run.c.tenant_id,
        run.c.status,
        run.c.fence,
        run.c.cancel_requested,
        run.c.deadline_at,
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
            type_=BigInteger,
        ),
    )
    .with_for_update(
        of=run,
    )
)


# Блокируем Lease только после родительской записи.
LOCK_HEARTBEAT_LEASE = (
    select(
        lease.c.run_id,
        lease.c.worker_id,
        lease.c.fence,
        lease.c.lease_until,
        lease.c.heartbeat_at,
    )
    .where(
        lease.c.run_id
        == bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
    )
    .with_for_update(
        of=lease,
    )
)


# Получаем реальное время PostgreSQL после блокировок.
GET_HEARTBEAT_DATABASE_TIME = select(
    func.clock_timestamp(),
)


# Обновляем только существующую действующую Lease.
UPDATE_HEARTBEAT_LEASE = (
    update(lease)
    .where(
        lease.c.run_id
        == bindparam(
            "target_run_id",
            type_=UUID(as_uuid=True),
        ),
        lease.c.worker_id
        == bindparam(
            "target_worker_id",
            type_=String(),
        ),
        lease.c.fence
        == bindparam(
            "target_fence",
            type_=BigInteger,
        ),
        lease.c.lease_until
        > bindparam(
            "database_now",
            type_=DateTime(timezone=True),
        ),
        lease.c.lease_until > func.clock_timestamp(),
        bindparam(
            "next_lease_until",
            type_=DateTime(timezone=True),
        )
        > func.clock_timestamp(),
    )
    .values(
        heartbeat_at=func.greatest(
            lease.c.heartbeat_at,
            bindparam(
                "database_now",
                type_=DateTime(timezone=True),
            ),
        ),
        lease_until=bindparam(
            "next_lease_until",
            type_=DateTime(timezone=True),
        ),
    )
    .returning(
        lease.c.lease_until,
    )
)
