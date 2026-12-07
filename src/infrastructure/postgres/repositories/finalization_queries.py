from sqlalchemy import (
    BigInteger,
    DateTime,
    SmallInteger,
    String,
    Text,
    bindparam,
    delete,
    exists,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import (
    ARRAY,
    JSONB,
    UUID,
)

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
from src.infrastructure.postgres.models.ai_run_result import (
    AiRunResult,
)
from src.infrastructure.postgres.models.ai_tenant_capacity import (
    AiTenantCapacity,
)

# ============================================================
# Общие параметры запросов.
# ============================================================


TARGET_RUN_ID = bindparam(
    "target_run_id",
    type_=UUID(as_uuid=True),
)

TARGET_TENANT_ID = bindparam(
    "target_tenant_id",
    type_=BigInteger(),
)

TARGET_SHARD_ID = bindparam(
    "target_shard_id",
    type_=SmallInteger(),
)

TARGET_WORKER_ID = bindparam(
    "target_worker_id",
    type_=String(),
)

EXPECTED_FENCE = bindparam(
    "expected_fence",
    type_=BigInteger(),
)

DATABASE_NOW = bindparam(
    "database_now",
    type_=DateTime(timezone=True),
)


# ============================================================
# Определение и блокировка Capacity.
# ============================================================


# Определяем текущее расположение tenant без блокировки записи.
RESOLVE_FINALIZATION_SHARD = select(
    AiTenantCapacity.shard_id,
).where(
    AiTenantCapacity.tenant_id == TARGET_TENANT_ID,
)


# Блокируем ёмкость шарда перед блокировкой tenant.
LOCK_FINALIZATION_SHARD = (
    select(
        AiCapacityShard.shard_id,
        AiCapacityShard.active_runs,
    )
    .where(
        AiCapacityShard.shard_id == TARGET_SHARD_ID,
    )
    .with_for_update(
        of=AiCapacityShard,
    )
)


# Блокируем ёмкость tenant после блокировки шарда.
LOCK_FINALIZATION_TENANT = (
    select(
        AiTenantCapacity.tenant_id,
        AiTenantCapacity.shard_id,
        AiTenantCapacity.active_runs,
    )
    .where(
        AiTenantCapacity.tenant_id == TARGET_TENANT_ID,
    )
    .with_for_update(
        of=AiTenantCapacity,
    )
)


# ============================================================
# Блокировка исследования и текущего поколения Worker Lease.
# ============================================================


# Блокируем исследование и получаем данные учёта ресурсов.
LOCK_FINALIZATION_RUN = (
    select(
        AiResearchRun.run_id,
        AiResearchRun.tenant_id,
        AiResearchRun.user_id,
        AiResearchRun.status,
        AiResearchRun.attempt,
        AiResearchRun.fence,
        AiResearchRun.event_seq,
        AiResearchRun.cancel_requested,
        AiResearchRun.deadline_at,
        AiResearchRun.budget_spent_usd,
        AiResearchRun.budget_reserved_usd,
        AiResearchRun.budget_unknown_usd,
        AiResearchRun.tokens_in,
        AiResearchRun.tokens_out,
        AiResearchRun.tokens_reserved,
        AiResearchRun.tokens_unknown,
        AiResearchRun.llm_calls,
        AiResearchRun.llm_calls_reserved,
        AiResearchRun.llm_calls_unknown,
        AiResearchRun.tool_calls,
        AiResearchRun.budget_overrun,
        AiResearchRun.usage_estimated,
        AiResearchRun.usage_version,
    )
    .where(
        AiResearchRun.run_id == TARGET_RUN_ID,
        AiResearchRun.tenant_id == TARGET_TENANT_ID,
    )
    .with_for_update(
        of=AiResearchRun,
    )
)


# Блокируем Worker Lease только после родительского исследования.
LOCK_FINALIZATION_LEASE = (
    select(
        AiRunLease.run_id,
        AiRunLease.worker_id,
        AiRunLease.fence,
        AiRunLease.heartbeat_at,
        AiRunLease.lease_until,
    )
    .where(
        AiRunLease.run_id == TARGET_RUN_ID,
    )
    .with_for_update(
        of=AiRunLease,
    )
)


# ============================================================
# Серверное время.
# ============================================================


# Получаем фактическое время PostgreSQL после захвата блокировок.
GET_FINALIZATION_DATABASE_TIME = select(
    func.clock_timestamp(),
)


# ============================================================
# Проверка ресурсных резервирований.
# ============================================================


# Получаем текущее состояние незавершённых резервирований.
CHECK_FINALIZATION_RESERVATIONS = select(
    AiResearchRun.budget_reserved_usd,
    AiResearchRun.tokens_reserved,
    AiResearchRun.llm_calls_reserved,
).where(
    AiResearchRun.run_id == TARGET_RUN_ID,
    AiResearchRun.tenant_id == TARGET_TENANT_ID,
)


# ============================================================
# Проверка актуальности Worker Lease.
# ============================================================


# Проверяем наличие действующего владения текущего поколения.
HAS_VALID_FINALIZATION_LEASE = exists(
    select(
        AiRunLease.run_id,
    )
    .where(
        AiRunLease.run_id == AiResearchRun.run_id,
        AiRunLease.worker_id == TARGET_WORKER_ID,
        AiRunLease.fence == EXPECTED_FENCE,
        AiRunLease.lease_until > func.clock_timestamp(),
    )
    .correlate(
        AiResearchRun,
    )
)


# ============================================================
# Финализация исследования.
# ============================================================


# Переводим только действующее поколение исследования
# в допустимое терминальное состояние.
FINALIZE_RUNNING_RESEARCH = (
    update(
        AiResearchRun,
    )
    .where(
        AiResearchRun.run_id == TARGET_RUN_ID,
        AiResearchRun.tenant_id == TARGET_TENANT_ID,
        AiResearchRun.status == ResearchStatus.RUNNING,
        AiResearchRun.fence == EXPECTED_FENCE,
        AiResearchRun.cancel_requested.is_(False),
        AiResearchRun.deadline_at > func.clock_timestamp(),
        AiResearchRun.budget_reserved_usd == 0,
        AiResearchRun.tokens_reserved == 0,
        AiResearchRun.llm_calls_reserved == 0,
        AiResearchRun.budget_unknown_usd == 0,
        AiResearchRun.tokens_unknown == 0,
        AiResearchRun.llm_calls_unknown == 0,
        HAS_VALID_FINALIZATION_LEASE,
    )
    .values(
        status=bindparam(
            "target_status",
            type_=AiResearchRun.status.type,
        ),
        result_kind=bindparam(
            "result_kind",
            type_=Text(),
        ),
        error_code=bindparam(
            "error_code",
            type_=Text(),
        ),
        finished_at=DATABASE_NOW,
        expires_at=bindparam(
            "expires_at",
            type_=DateTime(timezone=True),
        ),
        event_seq=AiResearchRun.event_seq + 1,
    )
    .returning(
        AiResearchRun.run_id,
        AiResearchRun.tenant_id,
        AiResearchRun.status,
        AiResearchRun.fence,
        AiResearchRun.event_seq,
        AiResearchRun.result_kind,
        AiResearchRun.error_code,
        AiResearchRun.finished_at,
        AiResearchRun.usage_version,
    )
    .execution_options(
        synchronize_session=False,
    )
)


# ============================================================
# Сохранение терминального результата.
# ============================================================


# Создаём неизменяемый результат завершённого исследования.
CREATE_FINALIZATION_RESULT = insert(
    AiRunResult,
).values(
    run_id=TARGET_RUN_ID,
    answer=bindparam(
        "answer",
        type_=JSONB(none_as_null=True),
    ),
    result_schema_version=bindparam(
        "result_schema_version",
        type_=BigInteger(),
    ),
    usage=bindparam(
        "usage",
        type_=JSONB(),
    ),
    warnings=bindparam(
        "warnings",
        type_=ARRAY(Text()),
    ),
    usage_version=bindparam(
        "usage_version",
        type_=BigInteger(),
    ),
    created_at=DATABASE_NOW,
    finalized_at=DATABASE_NOW,
)


# ============================================================
# Освобождение Tenant Capacity.
# ============================================================


# Освобождаем один активный слот tenant.
RELEASE_FINALIZATION_TENANT_CAPACITY = (
    update(
        AiTenantCapacity,
    )
    .where(
        AiTenantCapacity.tenant_id == TARGET_TENANT_ID,
        AiTenantCapacity.shard_id == TARGET_SHARD_ID,
        AiTenantCapacity.active_runs > 0,
    )
    .values(
        active_runs=AiTenantCapacity.active_runs - 1,
    )
    .returning(
        AiTenantCapacity.tenant_id,
        AiTenantCapacity.active_runs,
    )
    .execution_options(
        synchronize_session=False,
    )
)


# ============================================================
# Освобождение Shard Capacity.
# ============================================================


# Освобождаем один активный слот соответствующего шарда.
RELEASE_FINALIZATION_SHARD_CAPACITY = (
    update(
        AiCapacityShard,
    )
    .where(
        AiCapacityShard.shard_id == TARGET_SHARD_ID,
        AiCapacityShard.active_runs > 0,
    )
    .values(
        active_runs=AiCapacityShard.active_runs - 1,
    )
    .returning(
        AiCapacityShard.shard_id,
        AiCapacityShard.active_runs,
    )
    .execution_options(
        synchronize_session=False,
    )
)


# ============================================================
# Освобождение Worker Lease.
# ============================================================


# Удаляем владение только финализируемого поколения исследования.
DELETE_FINALIZATION_LEASE = (
    delete(
        AiRunLease,
    )
    .where(
        AiRunLease.run_id == TARGET_RUN_ID,
        AiRunLease.worker_id == TARGET_WORKER_ID,
        AiRunLease.fence == EXPECTED_FENCE,
    )
    .returning(
        AiRunLease.run_id,
    )
    .execution_options(
        synchronize_session=False,
    )
)


# ============================================================
# Создание терминального события.
# ============================================================


# Создаём терминальное событие исследования для WatchRun.
CREATE_FINALIZATION_EVENT = insert(
    AiRunEvent,
).values(
    run_id=TARGET_RUN_ID,
    seq=bindparam(
        "target_event_seq",
        type_=BigInteger(),
    ),
    type="run_finished",
    payload=bindparam(
        "event_payload",
        type_=JSONB(),
    ),
    created_at=DATABASE_NOW,
)
