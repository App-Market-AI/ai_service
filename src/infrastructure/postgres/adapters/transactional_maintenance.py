from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import (
    delete,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.application.schemas.maintenance import (
    MaintenanceBatchResult,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.events import ResearchEventType
from src.domain.research.maintenance import (
    MaintenanceAction,
    MaintenanceDecision,
    ResearchMaintenancePolicy,
)
from src.domain.research.reclaim import MAX_RECLAIM_ATTEMPTS
from src.infrastructure.postgres.mappers.finalization import (
    FinalizationMapper,
)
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
from src.infrastructure.postgres.repositories.maintenance_queries import (
    select_maintenance_candidates,
)


class MaintenanceConsistencyError(RuntimeError):
    """Обнаружено нарушение инвариантов обслуживания."""


class TransactionalMaintenanceAdapter:
    """Выполняет атомарное завершение просроченных исследований."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        max_attempts: int,
        retention_days: int,
    ) -> None:
        if type(max_attempts) is not int or max_attempts != MAX_RECLAIM_ATTEMPTS:
            raise ValueError(
                "Maintenance max_attempts must match PostgreSQL policy",
            )

        if retention_days <= 0:
            raise ValueError("Invalid retention_days")

        self._session_factory = session_factory

        self._max_attempts = max_attempts

        self._retention_days = retention_days

    async def sweep(
        self,
        *,
        batch_size: int,
    ) -> MaintenanceBatchResult:
        """Находит и последовательно обрабатывает кандидатов."""
        if not 1 <= batch_size <= 1000:
            raise ValueError("Invalid maintenance batch size")

        async with self._session_factory() as session:
            result = await session.execute(
                select_maintenance_candidates(
                    batch_size=batch_size,
                    max_attempts=self._max_attempts,
                ),
            )

            candidates = result.all()

        counters: Counter[MaintenanceAction] = Counter()

        for run_id, tenant_id in candidates:
            action = await self._process_candidate(
                run_id=run_id,
                tenant_id=tenant_id,
            )

            counters[action] += 1

        return MaintenanceBatchResult(
            scanned=len(candidates),
            cancelled=counters[MaintenanceAction.FINALIZE_CANCELLED],
            deadline_exceeded=counters[MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED],
            worker_lost=counters[MaintenanceAction.FINALIZE_WORKER_LOST],
            accounting_pending=counters[MaintenanceAction.WAIT_ACCOUNTING],
            skipped=counters[MaintenanceAction.NONE],
        )

    async def _process_candidate(
        self,
        *,
        run_id: UUID,
        tenant_id: int,
    ) -> MaintenanceAction:
        """Обрабатывает одного кандидата в отдельной транзакции."""
        async with (
            self._session_factory() as session,
            session.begin(),
        ):
            shard_id = await self._resolve_shard(
                session,
                tenant_id=tenant_id,
            )

            if shard_id is None:
                return MaintenanceAction.NONE

            locked = await self._lock_capacity(
                session,
                tenant_id=tenant_id,
                shard_id=shard_id,
            )

            if not locked:
                return MaintenanceAction.NONE

            run = await self._lock_run(
                session,
                run_id=run_id,
                tenant_id=tenant_id,
            )

            if run is None:
                return MaintenanceAction.NONE

            status = ResearchStatus(run["status"])

            if status.is_terminal:
                return MaintenanceAction.NONE

            lease = await self._read_lease(
                session,
                run_id=run_id,
            )

            now = await session.scalar(
                select(func.clock_timestamp()),
            )

            if not isinstance(now, datetime):
                raise MaintenanceConsistencyError(
                    "Database time is unavailable",
                )

            decision = ResearchMaintenancePolicy.decide(
                status=status,
                now=now,
                deadline_at=run["deadline_at"],
                cancel_requested=run["cancel_requested"],
                attempt=run["attempt"],
                max_attempts=self._max_attempts,
                lease_until=(lease["lease_until"] if lease is not None else None),
                accounting_pending=self._accounting_pending(run),
            )

            if not decision.should_finalize:
                return decision.action

            if status == ResearchStatus.RUNNING:
                if lease is None or lease["fence"] != run["fence"]:
                    raise MaintenanceConsistencyError(
                        "Research lease is inconsistent",
                    )

            elif lease is not None:
                raise MaintenanceConsistencyError(
                    "Accepted research has an unexpected lease",
                )

            await self._finalize(
                session,
                run=run,
                decision=decision,
                now=now,
                shard_id=shard_id,
                previous_status=status,
            )

            return decision.action

    @staticmethod
    async def _resolve_shard(
        session: AsyncSession,
        *,
        tenant_id: int,
    ) -> int | None:
        """Определяет текущее расположение Tenant."""
        return await session.scalar(
            select(
                AiTenantCapacity.shard_id,
            ).where(
                AiTenantCapacity.tenant_id == tenant_id,
            ),
        )

    @staticmethod
    async def _lock_capacity(
        session: AsyncSession,
        *,
        tenant_id: int,
        shard_id: int,
    ) -> bool:
        """Блокирует Capacity в порядке Shard → Tenant."""
        shard = await session.scalar(
            select(
                AiCapacityShard.shard_id,
            )
            .where(
                AiCapacityShard.shard_id == shard_id,
            )
            .with_for_update(
                of=AiCapacityShard,
            ),
        )

        if shard is None:
            raise MaintenanceConsistencyError(
                "Capacity shard is missing",
            )

        current_shard = await session.scalar(
            select(
                AiTenantCapacity.shard_id,
            )
            .where(
                AiTenantCapacity.tenant_id == tenant_id,
            )
            .with_for_update(
                of=AiTenantCapacity,
            ),
        )

        # Tenant мог быть перемещён во время Rebalancing.
        return current_shard == shard_id

    @staticmethod
    async def _lock_run(
        session: AsyncSession,
        *,
        run_id: UUID,
        tenant_id: int,
    ) -> Mapping[str, Any] | None:
        """Блокирует исследование и получает актуальный snapshot."""
        result = await session.execute(
            select(
                AiResearchRun.__table__,
            )
            .where(
                AiResearchRun.run_id == run_id,
                AiResearchRun.tenant_id == tenant_id,
            )
            .with_for_update(
                of=AiResearchRun,
            )
        )

        row = result.mappings().one_or_none()

        return dict(row) if row is not None else None

    @staticmethod
    async def _read_lease(
        session: AsyncSession,
        *,
        run_id: UUID,
    ) -> Mapping[str, Any] | None:
        """Получает Lease после блокировки родительского Run."""
        result = await session.execute(
            select(
                AiRunLease.worker_id,
                AiRunLease.fence,
                AiRunLease.lease_until,
            ).where(
                AiRunLease.run_id == run_id,
            ),
        )

        row = result.mappings().one_or_none()

        return dict(row) if row is not None else None

    @staticmethod
    def _accounting_pending(
        run: Mapping[str, Any],
    ) -> bool:
        """Проверяет наличие незавершённого учёта ресурсов."""
        return any(
            run[field] != 0
            for field in (
                "budget_reserved_usd",
                "budget_unknown_usd",
                "tokens_reserved",
                "tokens_unknown",
                "llm_calls_reserved",
                "llm_calls_unknown",
            )
        )

    async def _finalize(
        self,
        session: AsyncSession,
        *,
        run: Mapping[str, Any],
        decision: MaintenanceDecision,
        now: datetime,
        shard_id: int,
        previous_status: ResearchStatus,
    ) -> None:
        """Атомарно сохраняет терминальное состояние исследования."""
        if decision.status is None:
            raise MaintenanceConsistencyError(
                "Terminal status is missing",
            )

        error_code = (
            decision.error_code.value if decision.error_code is not None else None
        )

        event_seq = await session.scalar(
            update(AiResearchRun)
            .where(
                AiResearchRun.run_id == run["run_id"],
                AiResearchRun.tenant_id == run["tenant_id"],
                AiResearchRun.status == previous_status,
                AiResearchRun.fence == run["fence"],
            )
            .values(
                status=decision.status,
                result_kind=None,
                error_code=error_code,
                finished_at=now,
                expires_at=now + timedelta(days=self._retention_days),
                event_seq=AiResearchRun.event_seq + 1,
            )
            .returning(
                AiResearchRun.event_seq,
            )
            .execution_options(
                synchronize_session=False,
            ),
        )

        if event_seq is None:
            raise MaintenanceConsistencyError(
                "Research terminal transition failed",
            )

        await self._release_capacity(
            session,
            tenant_id=run["tenant_id"],
            shard_id=shard_id,
            previous_status=previous_status,
        )

        await session.execute(
            insert(AiRunResult).values(
                run_id=run["run_id"],
                answer=None,
                result_schema_version=None,
                usage=FinalizationMapper.usage_to_dict(
                    run,
                ),
                warnings=[],
                usage_version=run["usage_version"],
                created_at=now,
                finalized_at=now,
            ),
        )

        await session.execute(
            insert(AiRunEvent).values(
                run_id=run["run_id"],
                seq=event_seq,
                type=ResearchEventType.RUN_FINISHED.value,
                payload={
                    "status": decision.status.value,
                    "attempt": run["attempt"],
                    "fence": run["fence"],
                    "error_code": error_code,
                    "source": "maintenance",
                },
                created_at=now,
            ),
        )

        if previous_status == ResearchStatus.RUNNING:
            deleted = await session.scalar(
                delete(AiRunLease)
                .where(
                    AiRunLease.run_id == run["run_id"],
                    AiRunLease.fence == run["fence"],
                )
                .returning(
                    AiRunLease.run_id,
                ),
            )

            if deleted is None:
                raise MaintenanceConsistencyError(
                    "Research lease deletion failed",
                )

    @staticmethod
    async def _release_capacity(
        session: AsyncSession,
        *,
        tenant_id: int,
        shard_id: int,
        previous_status: ResearchStatus,
    ) -> None:
        """Освобождает ожидающий или активный слот исследования."""
        tenant = AiTenantCapacity

        shard = AiCapacityShard

        if previous_status == ResearchStatus.ACCEPTED:
            tenant_column = tenant.pending_runs

            shard_column = shard.pending_runs

        elif previous_status == ResearchStatus.RUNNING:
            tenant_column = tenant.active_runs

            shard_column = shard.active_runs

        else:
            raise MaintenanceConsistencyError(
                "Invalid capacity release status",
            )

        tenant_remaining = await session.scalar(
            update(tenant)
            .where(
                tenant.tenant_id == tenant_id,
                tenant_column > 0,
            )
            .values(
                {
                    tenant_column: tenant_column - 1,
                },
            )
            .returning(tenant_column)
            .execution_options(
                synchronize_session=False,
            ),
        )

        if tenant_remaining is None:
            raise MaintenanceConsistencyError(
                "Tenant capacity release failed",
            )

        shard_remaining = await session.scalar(
            update(shard)
            .where(
                shard.shard_id == shard_id,
                shard_column > 0,
            )
            .values(
                {
                    shard_column: shard_column - 1,
                },
            )
            .returning(shard_column)
            .execution_options(
                synchronize_session=False,
            ),
        )

        if shard_remaining is None:
            raise MaintenanceConsistencyError(
                "Shard capacity release failed",
            )
