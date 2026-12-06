import json
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import (
    String,
    cast,
    func,
    literal_column,
    select,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
    ClaimResearchResponseDTO,
    ResearchAssignmentDTO,
)
from src.application.schemas.execution_context import (
    ExecutionContextDTO,
)
from src.domain.research.claim_errors import (
    ClaimConsistencyError,
    ClaimLeaseLostError,
)
from src.domain.research.reclaim import (
    ReclaimPolicy,
)
from src.domain.research.scheduling import (
    FairSharePolicy,
    SchedulerPolicy,
    calculate_scheduler_accounting,
)
from src.infrastructure.postgres.mappers.execution_context_mapper import (
    ExecutionContextMapper,
)
from src.infrastructure.postgres.repositories.claim_queries import (
    CLAIM_LOCKED_RUN_SQL,
    CREATE_CLAIM_EVENT_SQL,
    CREATE_CLAIM_LEASE_SQL,
    GET_CLAIM_ASSIGNMENTS_BATCH_SQL,
    GET_COMPETING_VRUNTIME_SQL,
    GET_EXECUTION_CONTEXTS_SQL,
    GET_LOCKED_SHARD_SQL,
    LOCK_CLAIM_RUN_SQL,
    LOCK_CLAIM_SHARD_SQL,
    LOCK_CLAIM_TENANTS_SQL,
    UPDATE_CLAIM_SHARD_SQL,
    UPDATE_CLAIM_TENANT_SQL,
)
from src.infrastructure.postgres.repositories.execution_command_repository import (
    ExecutionCommandRepository,
)
from src.infrastructure.postgres.scheduler.reclaim import (
    TransactionalReclaim,
)

CLAIM_COMMAND_TYPE = "claim_research"


class TransactionalClaimAdapter:
    """Выполняет атомарное назначение исследований Worker."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        scheduler_policy: SchedulerPolicy,
        lease_seconds: int = 60,
        statement_timeout_ms: int = 2000,
        lock_timeout_ms: int = 500,
        receipt_retention_seconds: int = 86_400,
    ) -> None:
        if lease_seconds <= 0:
            raise ValueError("Invalid lease duration")

        if statement_timeout_ms <= 0:
            raise ValueError("Invalid statement timeout")

        if lock_timeout_ms <= 0:
            raise ValueError("Invalid lock timeout")

        if receipt_retention_seconds <= 0:
            raise ValueError("Invalid receipt retention")

        self._session_factory = session_factory

        self._scheduler_policy = scheduler_policy

        self._fair_share = FairSharePolicy(
            idle_credit=scheduler_policy.idle_credit,
        )

        self._lease_seconds = lease_seconds

        self._statement_timeout_ms = statement_timeout_ms

        self._lock_timeout_ms = lock_timeout_ms

        self._receipt_retention_seconds = receipt_retention_seconds

        self._reclaim = TransactionalReclaim(
            policy=ReclaimPolicy(
                max_attempts=scheduler_policy.max_attempts,
                lease_seconds=lease_seconds,
            ),
        )

    async def _load_execution_contexts(
        self,
        session: AsyncSession,
        *,
        assignments: tuple[ResearchAssignmentDTO, ...],
        worker_id: str,
    ) -> tuple[ExecutionContextDTO, ...]:
        """Загружает контексты всех назначенных исследований."""
        if not assignments:
            return ()

        requested = [
            {
                "run_id": str(assignment.run_id),
                "tenant_id": str(assignment.tenant_id),
                "fence": assignment.fence,
                "position": position,
            }
            for position, assignment in enumerate(assignments)
        ]

        result = await session.execute(
            GET_EXECUTION_CONTEXTS_SQL,
            {
                "assignments": json.dumps(requested),
                "worker_id": worker_id,
            },
        )

        rows = result.mappings().all()

        if len(rows) != len(assignments):
            raise ClaimLeaseLostError("Execution assignment is unavailable")

        return tuple(ExecutionContextMapper.to_dto(dict(row)) for row in rows)

    async def claim_batch(
        self,
        *,
        request: ClaimResearchDTO,
        request_hash: bytes,
        finalize_empty: bool,
    ) -> ClaimResearchResponseDTO:
        """Выполняет одну транзакционную попытку Claim."""
        async with self._session_factory() as session, session.begin():
            await self._initialize_transaction(
                session,
                worker_id=request.worker_id,
            )

            commands = ExecutionCommandRepository(
                session,
            )

            command = await commands.acquire(
                command_type=CLAIM_COMMAND_TYPE,
                caller_id=request.worker_id,
                command_id=request.claim_request_id,
                request_hash=request_hash,
                retention_seconds=(self._receipt_retention_seconds),
            )

            if command.completed_at is not None:
                if command.response is None:
                    raise ClaimConsistencyError("Missing command response")

                result = await self._replay(
                    session,
                    request=request,
                    response=command.response,
                )

                contexts = await self._load_execution_contexts(
                    session,
                    assignments=result.assignments,
                    worker_id=request.worker_id,
                )

                return replace(
                    result,
                    execution_contexts=contexts,
                )

            savepoint = await session.begin_nested()

            try:
                assignments = await self._reclaim.execute(
                    session,
                    request=request,
                )

                if assignments:
                    await savepoint.commit()
                else:
                    await savepoint.rollback()

            except BaseException:
                if savepoint.is_active:
                    await savepoint.rollback()

                raise

            # Если восстановленных исследований нет, выполняем обычный Fair-share Claim.
            if not assignments:
                assignments = await self._claim(
                    session,
                    request=request,
                )

            result = ClaimResearchResponseDTO(
                assignments=tuple(assignments),
                finalized=bool(assignments) or finalize_empty,
            )

            if not result.finalized:
                await session.rollback()

                return result

            contexts = await self._load_execution_contexts(
                session,
                assignments=result.assignments,
                worker_id=request.worker_id,
            )

            result = replace(
                result,
                execution_contexts=contexts,
            )

            await commands.complete(
                command=command,
                response=self._serialize(result),
            )

            return result

    async def _initialize_transaction(
        self,
        session: AsyncSession,
        *,
        worker_id: str,
    ) -> None:
        """Устанавливает security context и таймауты."""
        result = await session.execute(
            select(
                cast(
                    literal_column("session_user"),
                    String,
                ),
                cast(
                    literal_column("current_user"),
                    String,
                ),
                func.current_setting("row_security"),
            )
        )

        if tuple(result.one()) != (
            "ai_claim",
            "ai_claim",
            "on",
        ):
            raise ClaimConsistencyError("Invalid Claim database role")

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
                    "app.worker_id",
                    worker_id,
                    True,
                ),
            )
        )

    async def _claim(
        self,
        session: AsyncSession,
        *,
        request: ClaimResearchDTO,
    ) -> list[ResearchAssignmentDTO]:
        """Выбирает и назначает исследования одного шарда."""
        shard_id = await session.scalar(
            LOCK_CLAIM_SHARD_SQL,
            {
                "idle_credit": (self._scheduler_policy.idle_credit),
                "max_attempts": (self._scheduler_policy.max_attempts),
            },
        )

        if shard_id is None:
            return []

        shard_result = await session.execute(
            GET_LOCKED_SHARD_SQL,
            {
                "shard_id": shard_id,
            },
        )

        shard_row = shard_result.mappings().one()

        shard = dict(shard_row)

        tenant_result = await session.execute(
            LOCK_CLAIM_TENANTS_SQL,
            {
                "shard_id": shard_id,
            },
        )

        tenants = [dict(row) for row in tenant_result.mappings().all()]

        assignments: list[ResearchAssignmentDTO] = []

        while len(assignments) < request.max_n:
            if shard["pending_runs"] <= 0:
                break

            if shard["active_runs"] >= shard["max_active"]:
                break

            if not tenants:
                break

            tenants.sort(
                key=lambda tenant: (
                    self._fair_share.effective_vruntime(
                        current=tenant["virtual_runtime"],
                        reference=shard["scheduler_vruntime"],
                    ),
                    tenant["tenant_id"],
                )
            )

            tenant = tenants[0]

            if (
                tenant["pending_runs"] <= 0
                or tenant["active_runs"] >= tenant["max_active"]
            ):
                tenants.pop(0)

                continue

            assignment = await self._claim_one(
                session,
                request=request,
                shard=shard,
                tenant=tenant,
            )

            if assignment is None:
                tenants.pop(0)

                continue

            assignments.append(assignment)

        return assignments

    async def _claim_one(
        self,
        session: AsyncSession,
        *,
        request: ClaimResearchDTO,
        shard: dict[str, Any],
        tenant: dict[str, Any],
    ) -> ResearchAssignmentDTO | None:
        """Назначает одно исследование заблокированного tenant."""
        candidate_result = await session.execute(
            LOCK_CLAIM_RUN_SQL,
            {
                "tenant_id": tenant["tenant_id"],
                "max_attempts": (self._scheduler_policy.max_attempts),
            },
        )

        candidate = candidate_result.mappings().one_or_none()

        if candidate is None:
            return None

        claim_result = await session.execute(
            CLAIM_LOCKED_RUN_SQL,
            {
                "target_run_id": candidate["run_id"],
                "target_tenant_id": tenant["tenant_id"],
                "max_attempts": self._scheduler_policy.max_attempts,
            },
        )

        claimed = claim_result.mappings().one_or_none()

        if claimed is None:
            return None

        lease_until = await session.scalar(
            CREATE_CLAIM_LEASE_SQL,
            {
                "run_id": claimed["run_id"],
                "worker_id": request.worker_id,
                "fence": claimed["fence"],
                "claimed_at": claimed["claimed_at"],
                "deadline_at": claimed["deadline_at"],
                "lease_seconds": self._lease_seconds,
            },
        )

        if lease_until is None:
            raise ClaimConsistencyError("Worker lease was not created")

        min_competing_vruntime = await session.scalar(
            GET_COMPETING_VRUNTIME_SQL,
            {
                "shard_id": shard["shard_id"],
                "tenant_id": tenant["tenant_id"],
                "max_attempts": (self._scheduler_policy.max_attempts),
            },
        )

        accounting = calculate_scheduler_accounting(
            fair_share=self._fair_share,
            tenant_vruntime=tenant["virtual_runtime"],
            shard_vruntime=shard["scheduler_vruntime"],
            min_competing_vruntime=min_competing_vruntime,
            max_total_tokens=candidate["max_total_tokens"],
            weight=tenant["weight"],
        )

        updated_tenant_id = await session.scalar(
            UPDATE_CLAIM_TENANT_SQL,
            {
                "target_tenant_id": tenant["tenant_id"],
                "target_shard_id": shard["shard_id"],
                "virtual_runtime": accounting.tenant_vruntime,
            },
        )

        if updated_tenant_id != tenant["tenant_id"]:
            raise ClaimConsistencyError("Tenant capacity update failed")

        updated_shard_id = await session.scalar(
            UPDATE_CLAIM_SHARD_SQL,
            {
                "target_shard_id": shard["shard_id"],
                "scheduler_vruntime": accounting.shard_vruntime,
            },
        )

        if updated_shard_id != shard["shard_id"]:
            raise ClaimConsistencyError("Shard capacity update failed")

        await session.execute(
            CREATE_CLAIM_EVENT_SQL,
            {
                "run_id": claimed["run_id"],
                "event_seq": claimed["event_seq"],
                "attempt": claimed["attempt"],
                "claimed_at": claimed["claimed_at"],
            },
        )

        # Синхронизируем локальный snapshot
        # с изменениями текущей транзакции.
        tenant["pending_runs"] -= 1
        tenant["active_runs"] += 1

        tenant["virtual_runtime"] = accounting.tenant_vruntime

        shard["pending_runs"] -= 1
        shard["active_runs"] += 1

        shard["scheduler_vruntime"] = accounting.shard_vruntime

        return ResearchAssignmentDTO(
            run_id=claimed["run_id"],
            tenant_id=claimed["tenant_id"],
            worker_id=request.worker_id,
            attempt=claimed["attempt"],
            fence=claimed["fence"],
            lease_until=lease_until,
            deadline_at=claimed["deadline_at"],
        )

    async def _replay(
        self,
        session: AsyncSession,
        *,
        request: ClaimResearchDTO,
        response: dict[str, Any],
    ) -> ClaimResearchResponseDTO:
        """Восстанавливает назначения в едином PostgreSQL snapshot."""
        if response.get("version") != 1:
            raise ClaimConsistencyError("Unsupported claim receipt version")

        items = response.get("assignments")

        if not isinstance(items, list) or len(items) > request.max_n:
            raise ClaimConsistencyError("Invalid stored claim response")

        if not items:
            return ClaimResearchResponseDTO(
                assignments=(),
            )

        normalized: list[dict[str, Any]] = []

        seen_run_ids: set[UUID] = set()

        for position, item in enumerate(items):
            if not isinstance(item, dict):
                raise ClaimConsistencyError("Invalid stored assignment")

            try:
                run_id = UUID(item["run_id"])

                tenant_id = int(item["tenant_id"])

                fence = item["fence"]

                if (
                    run_id.int == 0
                    or run_id in seen_run_ids
                    or str(tenant_id) != item["tenant_id"]
                    or not 1 <= tenant_id <= 2**63 - 1
                    or type(fence) is not int
                    or not 1 <= fence <= 2**63 - 1
                ):
                    raise ValueError("Invalid assignment identity")

            except (KeyError, TypeError, ValueError) as exc:
                raise ClaimConsistencyError("Invalid stored assignment") from exc

            seen_run_ids.add(run_id)

            normalized.append(
                {
                    "run_id": str(run_id),
                    "tenant_id": str(tenant_id),
                    "fence": fence,
                    "position": position,
                }
            )

        result = await session.execute(
            GET_CLAIM_ASSIGNMENTS_BATCH_SQL,
            {
                "assignments": json.dumps(normalized),
                "worker_id": request.worker_id,
            },
        )

        rows = result.mappings().all()

        if len(rows) != len(normalized):
            raise ClaimLeaseLostError("Previously assigned research lease lost")

        assignments = tuple(
            ResearchAssignmentDTO(
                run_id=row["run_id"],
                tenant_id=row["tenant_id"],
                worker_id=row["worker_id"],
                attempt=row["attempt"],
                fence=row["fence"],
                lease_until=row["lease_until"],
                deadline_at=row["deadline_at"],
            )
            for row in rows
        )

        return ClaimResearchResponseDTO(
            assignments=assignments,
        )

    @staticmethod
    def _serialize(
        response: ClaimResearchResponseDTO,
    ) -> dict[str, Any]:
        """Формирует минимальный durable receipt."""
        return {
            "version": 1,
            "assignments": [
                {
                    "run_id": str(assignment.run_id),
                    "tenant_id": str(assignment.tenant_id),
                    "fence": assignment.fence,
                }
                for assignment in response.assignments
            ],
        }
