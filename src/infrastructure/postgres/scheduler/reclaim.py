from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
    ResearchAssignmentDTO,
)
from src.domain.research import ResearchStatus
from src.domain.research.claim_errors import (
    ClaimConsistencyError,
)
from src.domain.research.reclaim import (
    ReclaimPolicy,
)
from src.infrastructure.postgres.repositories.reclaim_queries import (
    CREATE_RECLAIM_EVENT,
    FIND_EXPIRED_RUNNING,
    GET_RECLAIM_DATABASE_TIME,
    HAS_RECLAIM_RECOVERY_STATE,
    LOCK_EXPIRED_LEASE,
    LOCK_EXPIRED_RUN,
    RECLAIM_LOCKED_RUN,
    REPLACE_EXPIRED_LEASE,
)

RESOURCE_FIELDS = (
    "budget_spent_usd",
    "budget_reserved_usd",
    "budget_unknown_usd",
    "tokens_in",
    "tokens_out",
    "tokens_reserved",
    "tokens_unknown",
    "llm_calls",
    "llm_calls_reserved",
    "llm_calls_unknown",
    "tool_calls",
)


class TransactionalReclaim:
    """Восстанавливает исследования с истёкшей Worker Lease."""

    def __init__(
        self,
        *,
        policy: ReclaimPolicy,
        scan_limit: int = 100,
    ) -> None:
        if type(scan_limit) is not int or scan_limit <= 0:
            raise ValueError("Invalid reclaim scan limit")

        self._policy = policy
        self._scan_limit = scan_limit

    async def execute(
        self,
        session: AsyncSession,
        *,
        request: ClaimResearchDTO,
    ) -> list[ResearchAssignmentDTO]:
        """Перехватывает исследования в существующей транзакции."""

        if not session.in_transaction():
            raise ClaimConsistencyError(
                "Reclaim requires an active transaction",
            )

        result = await session.execute(
            FIND_EXPIRED_RUNNING,
            {
                "max_attempts": self._policy.max_attempts,
                "batch_size": self._scan_limit,
            },
        )

        candidates = [dict(row) for row in result.mappings().all()]

        assignments: list[ResearchAssignmentDTO] = []

        # Соблюдаем стабильный порядок блокировки Run.
        candidates.sort(
            key=lambda item: item["run_id"].int,
        )

        for candidate in candidates:
            if len(assignments) >= request.max_n:
                break

            assignment = await self._reclaim_one(
                session,
                request=request,
                candidate=candidate,
            )

            if assignment is not None:
                assignments.append(assignment)

        return assignments

    async def _reclaim_one(
        self,
        session: AsyncSession,
        *,
        request: ClaimResearchDTO,
        candidate: Mapping[str, Any],
    ) -> ResearchAssignmentDTO | None:
        """Восстанавливает одно исследование под блокировками."""

        run_id: UUID = candidate["run_id"]
        tenant_id: int = candidate["tenant_id"]

        run_result = await session.execute(
            LOCK_EXPIRED_RUN,
            {
                "target_run_id": run_id,
                "target_tenant_id": tenant_id,
            },
        )

        run = run_result.mappings().one_or_none()

        if run is None:
            return None

        lease_result = await session.execute(
            LOCK_EXPIRED_LEASE,
            {
                "target_run_id": run_id,
                "expected_fence": run["fence"],
            },
        )

        lease = lease_result.mappings().one_or_none()

        if lease is None:
            return None

        # Получаем время после захвата блокировок.
        database_now = await session.scalar(
            GET_RECLAIM_DATABASE_TIME,
        )

        if not isinstance(database_now, datetime):
            raise ClaimConsistencyError(
                "Invalid PostgreSQL clock result",
            )

        recovery_state = await session.scalar(
            HAS_RECLAIM_RECOVERY_STATE,
            {
                "target_run_id": run_id,
            },
        )

        if type(recovery_state) is not bool:
            raise ClaimConsistencyError(
                "Invalid recovery state result",
            )

        has_resource_usage = self._has_resource_usage(
            dict(run),
        )

        decision = self._policy.evaluate(
            now=database_now,
            deadline_at=run["deadline_at"],
            lease_until=lease["lease_until"],
            is_running=(run["status"] == ResearchStatus.RUNNING),
            cancel_requested=run["cancel_requested"],
            attempt=run["attempt"],
            has_unknown_llm_operations=(recovery_state or has_resource_usage),
            checkpoint_is_safe=not recovery_state,
        )

        if not decision.eligible:
            return None

        next_lease_until = self._policy.calculate_lease_until(
            now=database_now,
            deadline_at=run["deadline_at"],
        )

        reclaimed_result = await session.execute(
            RECLAIM_LOCKED_RUN,
            {
                "target_run_id": run_id,
                "target_tenant_id": tenant_id,
                "expected_fence": run["fence"],
                "max_attempts": self._policy.max_attempts,
            },
        )

        reclaimed = reclaimed_result.mappings().one_or_none()

        if reclaimed is None:
            return None

        lease_result = await session.execute(
            REPLACE_EXPIRED_LEASE,
            {
                "target_run_id": run_id,
                "expected_fence": run["fence"],
                "target_worker_id": request.worker_id,
                "next_fence": reclaimed["fence"],
                "database_now": database_now,
                "next_lease_until": next_lease_until,
            },
        )

        replaced_lease = lease_result.mappings().one_or_none()

        if replaced_lease is None:
            # Родительский Run уже изменён.
            # Необходимо откатить всю команду Claim.
            raise ClaimConsistencyError(
                "Expired worker lease replacement failed",
            )

        await session.execute(
            CREATE_RECLAIM_EVENT,
            {
                "target_run_id": run_id,
                "target_event_seq": reclaimed["event_seq"],
                "next_attempt": reclaimed["attempt"],
                "next_fence": reclaimed["fence"],
                "database_now": database_now,
            },
        )

        return ResearchAssignmentDTO(
            run_id=run_id,
            tenant_id=tenant_id,
            worker_id=request.worker_id,
            attempt=reclaimed["attempt"],
            fence=reclaimed["fence"],
            lease_until=replaced_lease["lease_until"],
            deadline_at=reclaimed["deadline_at"],
        )

    @staticmethod
    def _has_resource_usage(
        run: Mapping[str, Any],
    ) -> bool:
        """Проверяет наличие расходов и резервов исследования."""
        return any(run[field] != 0 for field in RESOURCE_FIELDS)
