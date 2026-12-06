from collections import defaultdict
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import (
    String,
    func,
    literal_column,
    select,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatBatchResponseDTO,
    HeartbeatItemDTO,
    HeartbeatResultDTO,
)
from src.domain.research import ResearchStatus
from src.domain.research.heartbeat import (
    HeartbeatPolicy,
    LeaseHeartbeatStatus,
)
from src.infrastructure.postgres.repositories.heartbeat_queries import (
    GET_HEARTBEAT_DATABASE_TIME,
    LOCK_HEARTBEAT_LEASE,
    LOCK_HEARTBEAT_RUN,
    UPDATE_HEARTBEAT_LEASE,
)


class TransactionalHeartbeatAdapter:
    """Продлевает Worker Lease с проверкой владения."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        policy: HeartbeatPolicy,
        statement_timeout_ms: int = 2000,
        lock_timeout_ms: int = 500,
    ) -> None:
        if statement_timeout_ms <= 0:
            raise ValueError("Invalid statement timeout")

        if lock_timeout_ms <= 0:
            raise ValueError("Invalid lock timeout")

        self._session_factory = session_factory

        self._policy = policy

        self._statement_timeout_ms = statement_timeout_ms

        self._lock_timeout_ms = lock_timeout_ms

    async def heartbeat_batch(
        self,
        *,
        request: HeartbeatBatchDTO,
    ) -> HeartbeatBatchResponseDTO:
        """Обрабатывает исследования в tenant-scoped транзакциях."""
        grouped: dict[int, list[HeartbeatItemDTO]] = defaultdict(
            list,
        )

        for item in request.items:
            grouped[item.tenant_id].append(item)

        results: dict[UUID, HeartbeatResultDTO] = {}

        # Стабильный порядок обработки tenant.
        for tenant_id in sorted(grouped):
            tenant_results = await self._heartbeat_tenant(
                tenant_id=tenant_id,
                worker_id=request.worker_id,
                items=tuple(grouped[tenant_id]),
            )

            for result in tenant_results:
                results[result.run_id] = result

        # Возвращаем результаты в исходном порядке команды.
        return HeartbeatBatchResponseDTO(
            results=tuple(results[item.run_id] for item in request.items),
        )

    async def _heartbeat_tenant(
        self,
        *,
        tenant_id: int,
        worker_id: str,
        items: tuple[HeartbeatItemDTO, ...],
    ) -> tuple[HeartbeatResultDTO, ...]:
        """Обрабатывает Lease одного tenant в одной транзакции."""
        async with self._session_factory() as session:
            async with session.begin():
                await self._initialize_transaction(
                    session,
                    tenant_id=tenant_id,
                    worker_id=worker_id,
                )

                results: list[HeartbeatResultDTO] = []

                # Единый порядок блокировки исследований.
                ordered_items = sorted(
                    items,
                    key=lambda item: item.run_id.int,
                )

                for item in ordered_items:
                    result = await self._heartbeat_one(
                        session,
                        worker_id=worker_id,
                        item=item,
                    )

                    results.append(result)

            # Возвращаем результат только после COMMIT.
            return tuple(results)

    async def _initialize_transaction(
        self,
        session: AsyncSession,
        *,
        tenant_id: int,
        worker_id: str,
    ) -> None:
        """Устанавливает контекст защищённой execution-транзакции."""
        result = await session.execute(
            select(
                literal_column(
                    "session_user",
                    type_=String(),
                ),
                literal_column(
                    "current_user",
                    type_=String(),
                ),
                func.current_setting("row_security"),
            )
        )

        if tuple(result.one()) != (
            "ai_execution",
            "ai_execution",
            "on",
        ):
            raise RuntimeError(
                "Heartbeat requires execution database role",
            )

        await session.execute(
            select(
                func.set_config(
                    "statement_timeout",
                    f"{self._statement_timeout_ms}ms",
                    True,
                ),
                func.set_config(
                    "lock_timeout",
                    f"{self._lock_timeout_ms}ms",
                    True,
                ),
                func.set_config(
                    "app.tenant_id",
                    str(tenant_id),
                    True,
                ),
                func.set_config(
                    "app.worker_id",
                    worker_id,
                    True,
                ),
            )
        )

    async def _heartbeat_one(
        self,
        session: AsyncSession,
        *,
        worker_id: str,
        item: HeartbeatItemDTO,
    ) -> HeartbeatResultDTO:
        """Проверяет и продлевает Lease отдельного исследования."""
        run_result = await session.execute(
            LOCK_HEARTBEAT_RUN,
            {
                "target_run_id": item.run_id,
                "target_tenant_id": item.tenant_id,
            },
        )

        run = run_result.mappings().one_or_none()

        if run is None:
            return self._rejected(
                item,
                LeaseHeartbeatStatus.LEASE_LOST,
            )

        if run["status"] != ResearchStatus.RUNNING or run["fence"] != item.fence:
            return self._rejected(
                item,
                LeaseHeartbeatStatus.LEASE_LOST,
            )

        lease_result = await session.execute(
            LOCK_HEARTBEAT_LEASE,
            {
                "target_run_id": item.run_id,
            },
        )

        lease = lease_result.mappings().one_or_none()

        if lease is None:
            return self._rejected(
                item,
                LeaseHeartbeatStatus.LEASE_LOST,
            )

        # Время читается после получения всех необходимых блокировок.
        database_now = await session.scalar(
            GET_HEARTBEAT_DATABASE_TIME,
        )

        if not isinstance(database_now, datetime):
            raise RuntimeError(  # noqa: TRY004
                "Invalid PostgreSQL clock result",
            )

        decision = self._policy.evaluate(
            now=database_now,
            deadline_at=run["deadline_at"],
            lease_until=lease["lease_until"],
            is_running=True,
            cancel_requested=run["cancel_requested"],
            expected_worker_id=worker_id,
            actual_worker_id=lease["worker_id"],
            expected_fence=item.fence,
            actual_fence=lease["fence"],
        )

        if decision.status != LeaseHeartbeatStatus.EXTENDED:
            return self._rejected(
                item,
                decision.status,
            )

        if decision.lease_until is None:
            raise RuntimeError(
                "Heartbeat policy returned invalid decision",
            )

        updated_lease = await session.scalar(
            UPDATE_HEARTBEAT_LEASE,
            {
                "target_run_id": item.run_id,
                "target_worker_id": worker_id,
                "target_fence": item.fence,
                "database_now": database_now,
                "next_lease_until": decision.lease_until,
            },
        )

        if updated_lease is None:
            return self._rejected(
                item,
                LeaseHeartbeatStatus.LEASE_LOST,
            )

        return HeartbeatResultDTO(
            run_id=item.run_id,
            tenant_id=item.tenant_id,
            fence=item.fence,
            status=LeaseHeartbeatStatus.EXTENDED,
            lease_until=cast(
                datetime,
                updated_lease,
            ),
        )

    @staticmethod
    def _rejected(
        item: HeartbeatItemDTO,
        status: LeaseHeartbeatStatus,
    ) -> HeartbeatResultDTO:
        """Создаёт результат непродлённой Lease."""
        return HeartbeatResultDTO(
            run_id=item.run_id,
            tenant_id=item.tenant_id,
            fence=item.fence,
            status=status,
        )
