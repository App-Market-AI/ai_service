from typing import cast as type_cast

from sqlalchemy import (
    BigInteger,
    DateTime,
    Integer,
    Numeric,
    String,
    Table,
    bindparam,
    cast,
    column,
    func,
    insert,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from src.domain.research import ResearchStatus
from src.infrastructure.postgres.models.ai_capacity_shard import (
    AiCapacityShard,
)
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.models.ai_run_event import (
    AiRunEvent,
)
from src.infrastructure.postgres.models.ai_run_lease import (
    AiRunLease,
)
from src.infrastructure.postgres.models.ai_tenant_capacity import (
    AiTenantCapacity,
)

# Таблицы существующих ORM-моделей.
run: Table = type_cast(Table, AiResearchRun.__table__)
tenant: Table = type_cast(Table, AiTenantCapacity.__table__)
shard: Table = type_cast(Table, AiCapacityShard.__table__)
lease: Table = type_cast(Table, AiRunLease.__table__)
event: Table = type_cast(Table, AiRunEvent.__table__)


def create_database_clock():
    """Создаёт единый источник времени для SQL-запроса."""
    return (
        select(
            func.clock_timestamp().label("now"),
        )
        .cte("db_clock")
        .prefix_with("MATERIALIZED")
    )


# ============================================================
# Выбор и блокировка capacity shard.
# ============================================================

db_clock = create_database_clock()

eligible_run = (
    select(run.c.run_id)
    .where(
        run.c.tenant_id == tenant.c.tenant_id,
        run.c.status == ResearchStatus.ACCEPTED,
        run.c.available_at <= db_clock.c.now,
        run.c.deadline_at > db_clock.c.now,
        run.c.cancel_requested.is_(False),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer,
        ),
    )
    .correlate(tenant, db_clock)
    .exists()
)

ranked_shards = (
    select(
        shard.c.shard_id,
        func.min(
            func.greatest(
                tenant.c.virtual_runtime,
                shard.c.scheduler_vruntime
                - bindparam(
                    "idle_credit",
                    type_=Numeric(28, 12),
                ),
                0,
            )
        ).label("effective_vruntime"),
    )
    .select_from(
        shard.join(
            tenant,
            tenant.c.shard_id == shard.c.shard_id,
        ).join(
            db_clock,
            true(),
        )
    )
    .where(
        shard.c.pending_runs > 0,
        shard.c.active_runs < shard.c.max_active,
        tenant.c.pending_runs > 0,
        tenant.c.active_runs < tenant.c.max_active,
        eligible_run,
    )
    .group_by(shard.c.shard_id)
    .cte("ranked_shards")
    .prefix_with("MATERIALIZED")
)

LOCK_CLAIM_SHARD_SQL = (
    select(shard.c.shard_id)
    .select_from(
        shard.join(
            ranked_shards,
            ranked_shards.c.shard_id == shard.c.shard_id,
        )
    )
    .where(
        shard.c.pending_runs > 0,
        shard.c.active_runs < shard.c.max_active,
    )
    .order_by(
        ranked_shards.c.effective_vruntime.asc(),
        shard.c.shard_id.asc(),
    )
    .limit(1)
    .with_for_update(
        of=shard,
        skip_locked=True,
    )
)


# ============================================================
# Блокировка tenant внутри выбранного shard.
# ============================================================

LOCK_CLAIM_TENANTS_SQL = (
    select(
        tenant.c.tenant_id,
        tenant.c.shard_id,
        tenant.c.pending_runs,
        tenant.c.active_runs,
        tenant.c.max_active,
        tenant.c.weight,
        tenant.c.virtual_runtime,
    )
    .where(
        tenant.c.shard_id
        == bindparam(
            "shard_id",
            type_=shard.c.shard_id.type,
        ),
        tenant.c.pending_runs > 0,
        tenant.c.active_runs < tenant.c.max_active,
    )
    .order_by(
        tenant.c.tenant_id.asc(),
    )
    .with_for_update(
        of=tenant,
        skip_locked=True,
    )
)


# ============================================================
# Выбор и блокировка исследования.
# ============================================================

db_clock = create_database_clock()

LOCK_CLAIM_RUN_SQL = (
    select(
        run.c.run_id,
        run.c.tenant_id,
        run.c.user_id,
        run.c.attempt,
        run.c.fence,
        run.c.event_seq,
        run.c.deadline_at,
        run.c.max_total_tokens,
        run.c.started_at,
    )
    .select_from(
        run.join(
            db_clock,
            true(),
        )
    )
    .where(
        run.c.tenant_id
        == bindparam(
            "tenant_id",
            type_=BigInteger,
        ),
        run.c.status == ResearchStatus.ACCEPTED,
        run.c.available_at <= db_clock.c.now,
        run.c.deadline_at > db_clock.c.now,
        run.c.cancel_requested.is_(False),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer,
        ),
    )
    .order_by(
        run.c.available_at.asc(),
        run.c.created_at.asc(),
        run.c.run_id.asc(),
    )
    .limit(1)
    .with_for_update(
        of=run,
        skip_locked=True,
    )
)


# ============================================================
# Атомарное назначение исследования.
# ============================================================

db_clock = create_database_clock()

CLAIM_LOCKED_RUN_SQL = (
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
            type_=BigInteger,
        ),
        run.c.status == ResearchStatus.ACCEPTED,
        run.c.cancel_requested.is_(False),
        run.c.available_at <= db_clock.c.now,
        run.c.deadline_at > db_clock.c.now,
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer,
        ),
    )
    .values(
        status=ResearchStatus.RUNNING,
        attempt=run.c.attempt + 1,
        fence=run.c.fence + 1,
        started_at=func.coalesce(
            run.c.started_at,
            db_clock.c.now,
        ),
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
        db_clock.c.now.label("claimed_at"),
    )
)


# ============================================================
# Создание Worker Lease.
# ============================================================

claimed_at = bindparam(
    "claimed_at",
    type_=DateTime(timezone=True),
)

deadline_at = bindparam(
    "deadline_at",
    type_=DateTime(timezone=True),
)

CREATE_CLAIM_LEASE_SQL = (
    insert(lease)
    .values(
        run_id=bindparam(
            "run_id",
            type_=UUID(as_uuid=True),
        ),
        worker_id=bindparam(
            "worker_id",
            type_=String,
        ),
        fence=bindparam(
            "fence",
            type_=BigInteger,
        ),
        heartbeat_at=claimed_at,
        lease_until=func.least(
            deadline_at,
            claimed_at
            + func.make_interval(
                0,
                0,
                0,
                0,
                0,
                0,
                bindparam(
                    "lease_seconds",
                    type_=Integer,
                ),
            ),
        ),
    )
    .returning(
        lease.c.lease_until,
    )
)


# ============================================================
# Обновление tenant capacity.
# ============================================================

UPDATE_CLAIM_TENANT_SQL = (
    update(tenant)
    .where(
        tenant.c.tenant_id
        == bindparam(
            "target_tenant_id",
            type_=BigInteger,
        ),
        tenant.c.shard_id
        == bindparam(
            "target_shard_id",
            type_=shard.c.shard_id.type,
        ),
        tenant.c.pending_runs > 0,
        tenant.c.active_runs < tenant.c.max_active,
    )
    .values(
        pending_runs=tenant.c.pending_runs - 1,
        active_runs=tenant.c.active_runs + 1,
        virtual_runtime=bindparam(
            "virtual_runtime",
            type_=Numeric(28, 12),
        ),
    )
    .returning(
        tenant.c.tenant_id,
    )
)


# ============================================================
# Обновление shard capacity.
# ============================================================

UPDATE_CLAIM_SHARD_SQL = (
    update(shard)
    .where(
        shard.c.shard_id
        == bindparam(
            "target_shard_id",
            type_=shard.c.shard_id.type,
        ),
        shard.c.pending_runs > 0,
        shard.c.active_runs < shard.c.max_active,
    )
    .values(
        pending_runs=shard.c.pending_runs - 1,
        active_runs=shard.c.active_runs + 1,
        scheduler_vruntime=func.greatest(
            shard.c.scheduler_vruntime,
            bindparam(
                "scheduler_vruntime",
                type_=Numeric(28, 12),
            ),
        ),
    )
    .returning(
        shard.c.shard_id,
    )
)


# ============================================================
# Создание события назначения исследования.
# ============================================================

RUN_STARTED = "run_started"

CREATE_CLAIM_EVENT_SQL = insert(event).values(
    run_id=bindparam(
        "run_id",
        type_=UUID(as_uuid=True),
    ),
    seq=bindparam(
        "event_seq",
        type_=BigInteger,
    ),
    type=RUN_STARTED,
    payload=func.jsonb_build_object(
        "attempt",
        cast(
            bindparam(
                "attempt",
                type_=Integer,
            ),
            Integer,
        ),
    ),
    created_at=bindparam(
        "claimed_at",
        type_=DateTime(timezone=True),
    ),
)


# ============================================================
# Получение состояния заблокированного shard.
# ============================================================

GET_LOCKED_SHARD_SQL = select(
    shard.c.shard_id,
    shard.c.pending_runs,
    shard.c.active_runs,
    shard.c.max_active,
    shard.c.scheduler_vruntime,
).where(
    shard.c.shard_id
    == bindparam(
        "shard_id",
        type_=shard.c.shard_id.type,
    ),
)


# ============================================================
# Получение virtual runtime конкурирующих tenant.
# ============================================================

db_clock = create_database_clock()

competing_run = (
    select(run.c.run_id)
    .where(
        run.c.tenant_id == tenant.c.tenant_id,
        run.c.status == ResearchStatus.ACCEPTED,
        run.c.cancel_requested.is_(False),
        run.c.attempt
        < bindparam(
            "max_attempts",
            type_=Integer,
        ),
        run.c.available_at <= db_clock.c.now,
        run.c.deadline_at > db_clock.c.now,
    )
    .correlate(tenant, db_clock)
    .exists()
)

GET_COMPETING_VRUNTIME_SQL = (
    select(
        func.min(tenant.c.virtual_runtime),
    )
    .select_from(
        tenant.join(
            db_clock,
            true(),
        )
    )
    .where(
        tenant.c.shard_id
        == bindparam(
            "shard_id",
            type_=shard.c.shard_id.type,
        ),
        tenant.c.tenant_id
        != bindparam(
            "tenant_id",
            type_=BigInteger,
        ),
        tenant.c.pending_runs > 0,
        tenant.c.active_runs < tenant.c.max_active,
        competing_run,
    )
)


# ============================================================
# Восстановление batch назначений.
# ============================================================


def create_requested_assignments():
    """Преобразует JSONB receipt в типизированный набор назначений."""
    records = (
        func.jsonb_to_recordset(
            cast(
                bindparam(
                    "assignments",
                    type_=String,
                ),
                JSONB,
            ),
        )
        .table_valued(
            column(
                "run_id",
                UUID(as_uuid=True),
            ),
            column(
                "tenant_id",
                BigInteger,
            ),
            column(
                "fence",
                BigInteger,
            ),
            column(
                "position",
                Integer,
            ),
        )
        .render_derived(
            name="item",
            with_types=True,
        )
    )

    return (
        select(
            records.c.run_id,
            records.c.tenant_id,
            records.c.fence,
            records.c.position,
        )
        .cte("requested")
        .prefix_with("MATERIALIZED")
    )


def create_assignments_query(
    *,
    include_execution_context: bool,
):
    """Создаёт запрос проверки назначений Worker."""
    requested = create_requested_assignments()

    clock = create_database_clock()

    columns = [
        run.c.run_id,
        run.c.tenant_id,
        run.c.attempt,
        run.c.fence,
        run.c.deadline_at,
        lease.c.worker_id,
        lease.c.lease_until,
        requested.c.position,
    ]

    if include_execution_context:
        columns.extend(
            [
                run.c.user_id,
                run.c.request,
                run.c.identity_snapshot,
                run.c.effective_limits,
                run.c.payload_schema_version,
                run.c.state_schema_version,
                run.c.graph_version,
                run.c.model_policy_version,
            ]
        )

    source = (
        requested.join(
            run,
            (run.c.run_id == requested.c.run_id)
            & (run.c.tenant_id == requested.c.tenant_id)
            & (run.c.fence == requested.c.fence),
        )
        .join(
            lease,
            (lease.c.run_id == run.c.run_id) & (lease.c.fence == requested.c.fence),
        )
        .join(
            clock,
            true(),
        )
    )

    return (
        select(*columns)
        .select_from(source)
        .where(
            run.c.status == ResearchStatus.RUNNING,
            run.c.cancel_requested.is_(False),
            lease.c.worker_id
            == bindparam(
                "worker_id",
                type_=String,
            ),
            lease.c.lease_until > clock.c.now,
            run.c.deadline_at > clock.c.now,
        )
        .order_by(
            requested.c.position.asc(),
        )
    )


GET_CLAIM_ASSIGNMENTS_BATCH_SQL = create_assignments_query(
    include_execution_context=False,
)

GET_EXECUTION_CONTEXTS_SQL = create_assignments_query(
    include_execution_context=True,
)
