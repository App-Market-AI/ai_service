import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import String, func, literal_column, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationDTO,
    ResearchFinalizationResultDTO,
)
from src.application.services.finalization_request_hash import (
    FINALIZATION_COMMAND_TYPE,
    calculate_finalization_request_hash,
)
from src.domain.research.claim_errors import (
    ClaimConsistencyError,
    ClaimIdempotencyConflictError,
    ClaimReceiptExpiredError,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import (
    FinalizationOperation,
    FinalizationPolicy,
    FinalizationStatus,
)
from src.domain.research.finalization_errors import (
    FinalizationConsistencyError,
    FinalizationIdempotencyConflictError,
    FinalizationOwnershipChangedError,
    FinalizationReceiptExpiredError,
    FinalizationReservationsPendingError,
    FinalizationShardChangedError,
)
from src.infrastructure.postgres.mappers.finalization import (
    FinalizationMapper,
)
from src.infrastructure.postgres.repositories.execution_command_repository import (
    ExecutionCommandRepository,
)
from src.infrastructure.postgres.repositories.finalization_queries import (
    CREATE_FINALIZATION_EVENT,
    CREATE_FINALIZATION_RESULT,
    DELETE_FINALIZATION_LEASE,
    FINALIZE_RUNNING_RESEARCH,
    GET_FINALIZATION_DATABASE_TIME,
    LOCK_FINALIZATION_LEASE,
    LOCK_FINALIZATION_RUN,
    LOCK_FINALIZATION_SHARD,
    LOCK_FINALIZATION_TENANT,
    RELEASE_FINALIZATION_SHARD_CAPACITY,
    RELEASE_FINALIZATION_TENANT_CAPACITY,
    RESOLVE_FINALIZATION_SHARD,
)


class TransactionalFinalizationAdapter:
    """Атомарно завершает исследования текущего поколения Worker."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        statement_timeout_ms: int = 2000,
        lock_timeout_ms: int = 500,
        receipt_retention_seconds: int = 86_400,
        result_retention_days: int = 30,
    ) -> None:
        if statement_timeout_ms <= 0:
            raise ValueError(
                "Invalid statement timeout",
            )

        if lock_timeout_ms <= 0:
            raise ValueError(
                "Invalid lock timeout",
            )

        if receipt_retention_seconds <= 0:
            raise ValueError(
                "Invalid receipt retention",
            )

        if result_retention_days <= 0:
            raise ValueError(
                "Invalid result retention",
            )

        self._session_factory = session_factory

        self._statement_timeout_ms = statement_timeout_ms

        self._lock_timeout_ms = lock_timeout_ms

        self._receipt_retention_seconds = receipt_retention_seconds

        self._result_retention_days = result_retention_days

    async def complete(
        self,
        *,
        request: CompleteResearchDTO,
    ) -> ResearchFinalizationResultDTO:
        """Сохраняет успешный результат исследования."""
        return await self._finalize(
            request=request,
        )

    async def fail(
        self,
        *,
        request: FailResearchDTO,
    ) -> ResearchFinalizationResultDTO:
        """Завершает исследование с доменной ошибкой."""
        return await self._finalize(
            request=request,
        )

    async def _finalize(
        self,
        *,
        request: ResearchFinalizationDTO,
    ) -> ResearchFinalizationResultDTO:
        """Выполняет идемпотентную транзакцию финализации."""
        try:
            async with self._session_factory() as session:
                async with session.begin():
                    await self._initialize_transaction(
                        session,
                        request=request,
                    )

                    commands = ExecutionCommandRepository(
                        session,
                    )

                    command = await commands.acquire(
                        command_type=FINALIZATION_COMMAND_TYPE,
                        caller_id=request.context.worker_id,
                        command_id=(request.context.finalization_request_id),
                        request_hash=(
                            calculate_finalization_request_hash(
                                request,
                            )
                        ),
                        retention_seconds=(self._receipt_retention_seconds),
                    )

                    if command.completed_at is not None:
                        if command.response is None:
                            raise FinalizationConsistencyError(
                                "Missing finalization command response",
                            )

                        result = FinalizationMapper.response_from_dict(
                            request=request,
                            response=command.response,
                        )

                    else:
                        result = await self._execute_finalization(
                            session,
                            request=request,
                        )

                        await commands.complete(
                            command=command,
                            response=(
                                FinalizationMapper.response_to_dict(
                                    result,
                                )
                            ),
                        )

                # Результат возвращается только после COMMIT.
                return result

        except ClaimIdempotencyConflictError as error:
            raise FinalizationIdempotencyConflictError(
                "Finalization command payload conflict",
            ) from error

        except ClaimReceiptExpiredError as error:
            raise FinalizationReceiptExpiredError(
                "Finalization command receipt expired",
            ) from error

        except ClaimConsistencyError as error:
            raise FinalizationConsistencyError(
                "Finalization command is inconsistent",
            ) from error

    async def _initialize_transaction(
        self,
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
    ) -> None:
        """Устанавливает контекст защищённой транзакции."""
        identity = await session.execute(
            select(
                literal_column(
                    "session_user",
                    type_=String(),
                ),
                literal_column(
                    "current_user",
                    type_=String(),
                ),
                func.current_setting(
                    "row_security",
                ),
            )
        )

        if tuple(identity.one()) != (
            "ai_finalization",
            "ai_finalization",
            "on",
        ):
            raise FinalizationConsistencyError(
                "Finalization requires dedicated database role",
            )

        context = request.context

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
                    str(context.tenant_id),
                    True,
                ),
                func.set_config(
                    "app.worker_id",
                    context.worker_id,
                    True,
                ),
                func.set_config(
                    "app.run_id",
                    str(context.run_id),
                    True,
                ),
                func.set_config(
                    "app.fence",
                    str(context.fence),
                    True,
                ),
                func.set_config(
                    "app.finalization_request_id",
                    str(context.finalization_request_id),
                    True,
                ),
            )
        )

    async def _lock_capacity(
        self,
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
    ) -> int | None:
        """Блокирует shard и tenant в установленном порядке."""
        tenant_parameters = {
            "target_tenant_id": request.context.tenant_id,
        }

        shard_id = await session.scalar(
            RESOLVE_FINALIZATION_SHARD,
            tenant_parameters,
        )

        if shard_id is None:
            return None

        shard_result = await session.execute(
            LOCK_FINALIZATION_SHARD,
            {
                "target_shard_id": shard_id,
            },
        )

        shard = shard_result.mappings().one_or_none()

        if shard is None:
            raise FinalizationConsistencyError(
                "Finalization capacity shard is unavailable",
            )

        tenant_result = await session.execute(
            LOCK_FINALIZATION_TENANT,
            tenant_parameters,
        )

        tenant = tenant_result.mappings().one_or_none()

        if tenant is None:
            raise FinalizationShardChangedError(
                "Finalization tenant capacity changed",
            )

        if tenant["shard_id"] != shard_id:
            raise FinalizationShardChangedError(
                "Finalization tenant shard changed",
            )

        return int(shard_id)

    async def _execute_finalization(
        self,
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
    ) -> ResearchFinalizationResultDTO:
        """Проверяет владение и финализирует исследование."""
        context = request.context

        shard_id = await self._lock_capacity(
            session,
            request=request,
        )

        if shard_id is None:
            return self._rejected(
                request=request,
                status=FinalizationStatus.LEASE_LOST,
            )

        run_result = await session.execute(
            LOCK_FINALIZATION_RUN,
            {
                "target_run_id": context.run_id,
                "target_tenant_id": context.tenant_id,
            },
        )

        run_row = run_result.mappings().one_or_none()

        if run_row is None:
            return self._rejected(
                request=request,
                status=FinalizationStatus.LEASE_LOST,
            )

        run: dict[str, Any] = dict(run_row)

        if run["status"] != ResearchStatus.RUNNING or run["fence"] != context.fence:
            return self._rejected(
                request=request,
                status=FinalizationStatus.LEASE_LOST,
            )

        lease_result = await session.execute(
            LOCK_FINALIZATION_LEASE,
            {
                "target_run_id": context.run_id,
            },
        )

        lease = lease_result.mappings().one_or_none()

        if lease is None:
            return self._rejected(
                request=request,
                status=FinalizationStatus.LEASE_LOST,
            )

        database_now = await session.scalar(
            GET_FINALIZATION_DATABASE_TIME,
        )

        if not isinstance(database_now, datetime):
            raise FinalizationConsistencyError(
                "Invalid PostgreSQL clock result",
            )

        operation = (
            FinalizationOperation.COMPLETE
            if isinstance(request, CompleteResearchDTO)
            else FinalizationOperation.FAIL
        )

        decision = FinalizationPolicy.evaluate(
            operation=operation,
            now=database_now,
            current_status=ResearchStatus(run["status"]),
            deadline_at=run["deadline_at"],
            cancel_requested=run["cancel_requested"],
            expected_worker_id=context.worker_id,
            expected_fence=context.fence,
            run_fence=run["fence"],
            actual_worker_id=lease["worker_id"],
            lease_fence=lease["fence"],
            lease_until=lease["lease_until"],
        )

        if decision.status != FinalizationStatus.APPLIED:
            return self._rejected(
                request=request,
                status=decision.status,
            )

        if decision.target_status is None:
            raise FinalizationConsistencyError(
                "Finalization target status is missing",
            )

        self._validate_resource_accounting(
            run,
        )

        terminal_run = await self._persist_terminal_run(
            session,
            request=request,
            target_status=decision.target_status,
        )

        await self._persist_terminal_result(
            session,
            request=request,
            run=run,
            terminal_run=terminal_run,
        )

        await self._persist_terminal_event(
            session,
            request=request,
            run=run,
            terminal_run=terminal_run,
        )

        await self._release_capacity(
            session,
            request=request,
            shard_id=shard_id,
        )

        await self._delete_lease(
            session,
            request=request,
        )

        return ResearchFinalizationResultDTO(
            run_id=context.run_id,
            tenant_id=context.tenant_id,
            fence=context.fence,
            finalization_request_id=(context.finalization_request_id),
            status=FinalizationStatus.APPLIED,
            run_status=ResearchStatus(
                terminal_run["status"],
            ),
            finalized_at=terminal_run["finished_at"],
            event_seq=terminal_run["event_seq"],
        )

    @staticmethod
    def _validate_resource_accounting(
        run: Mapping[str, Any],
    ) -> None:
        """Запрещает финализацию неразрешённых резервирований."""
        reserved_fields = (
            "budget_reserved_usd",
            "tokens_reserved",
            "llm_calls_reserved",
        )

        unknown_fields = (
            "budget_unknown_usd",
            "tokens_unknown",
            "llm_calls_unknown",
        )

        if any(run[field] != 0 for field in reserved_fields):
            raise FinalizationReservationsPendingError(
                "Research contains active resource reservations",
            )

        if any(run[field] != 0 for field in unknown_fields):
            raise FinalizationReservationsPendingError(
                "Research contains unresolved resource accounting",
            )

    async def _persist_terminal_run(
        self,
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
        target_status: ResearchStatus,
    ) -> dict[str, Any]:
        """Выполняет защищённый переход в терминальное состояние."""
        context = request.context

        expected_status = (
            ResearchStatus.SUCCEEDED
            if isinstance(request, CompleteResearchDTO)
            else ResearchStatus.FAILED
        )

        if target_status != expected_status:
            raise FinalizationConsistencyError(
                "Invalid finalization target status",
            )

        database_now = await session.scalar(
            GET_FINALIZATION_DATABASE_TIME,
        )

        if not isinstance(database_now, datetime):
            raise FinalizationConsistencyError(
                "Invalid PostgreSQL clock result",
            )

        parameters: dict[str, Any] = {
            "target_run_id": context.run_id,
            "target_tenant_id": context.tenant_id,
            "target_worker_id": context.worker_id,
            "expected_fence": context.fence,
            "target_status": target_status,
            "database_now": database_now,
            "expires_at": (
                database_now
                + timedelta(
                    days=self._result_retention_days,
                )
            ),
        }

        if isinstance(request, CompleteResearchDTO):
            parameters.update(
                {
                    "result_kind": request.result_kind.value,
                    "error_code": None,
                }
            )

        else:
            parameters.update(
                {
                    "result_kind": None,
                    "error_code": request.error_code.value,
                }
            )

        updated = await session.execute(
            FINALIZE_RUNNING_RESEARCH,
            parameters,
        )

        terminal_run = updated.mappings().one_or_none()

        if terminal_run is None:
            raise FinalizationOwnershipChangedError(
                "Research ownership changed before finalization",
            )

        return dict(terminal_run)

    @staticmethod
    async def _persist_terminal_result(
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
        run: Mapping[str, Any],
        terminal_run: Mapping[str, Any],
    ) -> None:
        """Создаёт неизменяемый результат исследования."""
        usage = FinalizationMapper.usage_to_dict(
            run,
        )

        parameters: dict[str, Any] = {
            "target_run_id": request.context.run_id,
            "usage": usage,
            "usage_version": terminal_run["usage_version"],
            "database_now": terminal_run["finished_at"],
        }

        if isinstance(request, CompleteResearchDTO):
            parameters.update(
                {
                    "answer": json.loads(
                        request.result_json,
                    ),
                    "result_schema_version": (request.result_schema_version),
                    "warnings": list(request.warnings),
                }
            )

        else:
            parameters.update(
                {
                    "answer": None,
                    "result_schema_version": None,
                    "warnings": [],
                }
            )

        await session.execute(
            CREATE_FINALIZATION_RESULT,
            parameters,
        )

    @staticmethod
    async def _persist_terminal_event(
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
        run: Mapping[str, Any],
        terminal_run: Mapping[str, Any],
    ) -> None:
        """Создаёт durable событие завершения исследования."""
        payload = FinalizationMapper.event_to_dict(
            request=request,
            run=run,
            target_status=ResearchStatus(
                terminal_run["status"],
            ),
        )

        await session.execute(
            CREATE_FINALIZATION_EVENT,
            {
                "target_run_id": request.context.run_id,
                "target_event_seq": terminal_run["event_seq"],
                "event_payload": payload,
                "database_now": terminal_run["finished_at"],
            },
        )

    @staticmethod
    async def _release_capacity(
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
        shard_id: int,
    ) -> None:
        """Освобождает активные слоты tenant и shard."""
        tenant_result = await session.execute(
            RELEASE_FINALIZATION_TENANT_CAPACITY,
            {
                "target_tenant_id": request.context.tenant_id,
                "target_shard_id": shard_id,
            },
        )

        if tenant_result.mappings().one_or_none() is None:
            raise FinalizationConsistencyError(
                "Failed to release tenant active capacity",
            )

        shard_result = await session.execute(
            RELEASE_FINALIZATION_SHARD_CAPACITY,
            {
                "target_shard_id": shard_id,
            },
        )

        if shard_result.mappings().one_or_none() is None:
            raise FinalizationConsistencyError(
                "Failed to release shard active capacity",
            )

    @staticmethod
    async def _delete_lease(
        session: AsyncSession,
        *,
        request: ResearchFinalizationDTO,
    ) -> None:
        """Удаляет Lease финализированного поколения."""
        context = request.context

        deleted = await session.scalar(
            DELETE_FINALIZATION_LEASE,
            {
                "target_run_id": context.run_id,
                "target_worker_id": context.worker_id,
                "expected_fence": context.fence,
            },
        )

        if deleted != context.run_id:
            raise FinalizationConsistencyError(
                "Failed to delete finalized research lease",
            )

    @staticmethod
    def _rejected(
        *,
        request: ResearchFinalizationDTO,
        status: FinalizationStatus,
    ) -> ResearchFinalizationResultDTO:
        """Создаёт результат неприменённой команды."""
        context = request.context

        return ResearchFinalizationResultDTO(
            run_id=context.run_id,
            tenant_id=context.tenant_id,
            fence=context.fence,
            finalization_request_id=(context.finalization_request_id),
            status=status,
        )
