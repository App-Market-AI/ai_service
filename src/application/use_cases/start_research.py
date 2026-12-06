import asyncio
from dataclasses import dataclass
from datetime import datetime
from hmac import compare_digest
from uuid import uuid4

from src.application.ports.research_repository import (
    ExistingResearch,
)
from src.application.ports.unit_of_work import (
    UnitOfWorkFactoryPort,
)
from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.application.schemas.research_response import (
    StartResearchResponseDTO,
)
from src.application.services.admission_control import (
    AdmissionControlService,
)
from src.domain.research.capacity import (
    CapacityLimits,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import (
    DeadlineExceededError,
    IdempotencyConflictError,
    ResearchNotFoundError,
)
from src.domain.research.events import (
    ResearchEvent,
    ResearchEventType,
)
from src.domain.research.limits import LimitsPolicy
from src.domain.research.models import ResearchRequest
from src.domain.research.persistence_errors import (
    ResearchDataIntegrityError,
    ResearchDuplicateRequestError,
)
from src.domain.research.policies import (
    ResearchLifecyclePolicy,
)
from src.domain.tenant.admission_policy import (
    AdmissionPolicy,
)


@dataclass(frozen=True, slots=True)
class StartResearchConfig:
    """Конфигурация принятия нового исследования."""

    tenant_limits: CapacityLimits

    tenant_weight: int = 1

    graph_version: str = "1"

    state_schema_version: int = 1

    model_policy_version: str = "1"

    operation_timeout_seconds: float = 5.0

    retry_after_seconds: int = 3

    max_query_length: int = 10_000

    def __post_init__(self) -> None:
        """Проверяет параметры конфигурации."""
        if not 1 <= self.tenant_weight <= 10:
            raise ValueError("Invalid tenant weight")

        if (
            type(self.max_query_length) is not int
            or not 1 <= self.max_query_length <= 10_000
        ):
            raise ValueError("Invalid maximum query length")

        if not self.graph_version.strip():
            raise ValueError("Invalid graph version")

        if self.state_schema_version <= 0:
            raise ValueError("Invalid state schema version")

        if not self.model_policy_version.strip():
            raise ValueError("Invalid model policy version")

        if not 0 < self.operation_timeout_seconds <= 60:
            raise ValueError("Invalid operation timeout")

        if not 1 <= self.retry_after_seconds <= 3600:
            raise ValueError("Invalid retry delay")


class StartResearchService:
    """Принимает исследования с гарантией идемпотентности."""

    def __init__(
        self,
        unit_of_work_factory: UnitOfWorkFactoryPort,
        limits_policy: LimitsPolicy,
        config: StartResearchConfig,
    ) -> None:
        self._unit_of_work_factory = unit_of_work_factory

        self._config = config

        self._admission_control = AdmissionControlService(
            policy=AdmissionPolicy(
                limits_policy=limits_policy,
                max_query_length=config.max_query_length,
            ),
            retry_after_seconds=config.retry_after_seconds,
        )

    @staticmethod
    def _existing_response(
        *,
        request: StartResearchDTO,
        existing: ExistingResearch,
        payload_hash: bytes,
    ) -> StartResearchResponseDTO:
        """Проверяет владельца и содержимое повторного запроса."""
        # Сначала проверяем владельца исследования.
        # Не раскрываем существование чужого Run.
        if existing.identity != request.identity:
            raise ResearchNotFoundError()

        if existing.payload_schema_version != 1:
            raise ResearchDataIntegrityError(
                "Unsupported research payload schema version"
            )

        # Затем проверяем соответствие payload.
        if not compare_digest(
            existing.payload_hash,
            payload_hash,
        ):
            raise IdempotencyConflictError()

        return StartResearchResponseDTO(
            run_id=existing.run_id,
            status=ResearchStatus(existing.status),
        )

    @staticmethod
    def _create_accepted_event(
        *,
        run_id,
        event_seq: int,
        created_at: datetime,
    ) -> ResearchEvent:
        """Создаёт первое durable событие исследования."""
        return ResearchEvent(
            run_id=run_id,
            seq=event_seq,
            event_type=ResearchEventType.RUN_ACCEPTED,
            payload_json='{"status":"accepted"}',
            created_at=created_at,
        )

    async def _execute(
        self,
        request: StartResearchDTO,
    ) -> StartResearchResponseDTO:
        """Выполняет транзакционный сценарий StartResearch."""
        payload_hash = request.payload_hash()

        async with self._unit_of_work_factory() as uow:
            # 1. Проверяем идемпотентность до capacity limits.
            existing = await uow.research.find_by_request_id(
                tenant_id=request.identity.tenant_id,
                request_id=request.request_id,
            )

            if existing is not None:
                return self._existing_response(
                    request=request,
                    existing=existing,
                    payload_hash=payload_hash,
                )

            # 2. Сериализуем admission внутри соответствующего shard.
            await uow.capacity.lock_admission(
                tenant_id=request.identity.tenant_id,
            )

            # 3. Повторно проверяем существующий request_id.
            existing = await uow.research.find_by_request_id(
                tenant_id=request.identity.tenant_id,
                request_id=request.request_id,
            )

            if existing is not None:
                return self._existing_response(
                    request=request,
                    existing=existing,
                    payload_hash=payload_hash,
                )

            # 4. Вычисляем фактически разрешённые лимиты.
            effective_limits = await self._admission_control.admit(
                request=request,
                capacity_repository=uow.capacity,
                tenant_limits=self._config.tenant_limits,
                tenant_weight=self._config.tenant_weight,
            )

            # 6. Используем время PostgreSQL.
            now = await uow.research.database_now()

            # 7. Создаём неизменяемый запрос исследования.
            research_request = ResearchRequest(
                request_id=request.request_id,
                identity=request.identity,
                query=request.query,
                requested_limits=request.limits,
                effective_limits=effective_limits,
                payload_hash=payload_hash,
            )

            # 8. Создаём начальное состояние ACCEPTED.
            run = ResearchLifecyclePolicy.create(
                run_id=uuid4(),
                request=research_request,
                now=now,
                graph_version=self._config.graph_version,
                state_schema_version=(self._config.state_schema_version),
                model_policy_version=(self._config.model_policy_version),
            )

            # 9. Сохраняем исследование и начальный бюджет.
            await uow.research.create(run)

            # 10. Сохраняем первое durable событие.
            event = self._create_accepted_event(
                run_id=run.run_id,
                event_seq=run.event_seq,
                created_at=now,
            )

            await uow.events.append(event)

            response = StartResearchResponseDTO(
                run_id=run.run_id,
                status=run.status,
            )

            # 11. Атомарно фиксируем все изменения.
            await uow.commit()

            return response

    async def _resolve_duplicate_request(
        self,
        request: StartResearchDTO,
    ) -> StartResearchResponseDTO:
        """Разрешает конфликт после отката исходной транзакции."""
        payload_hash = request.payload_hash()

        async with self._unit_of_work_factory() as uow:
            existing = await uow.research.find_by_request_id(
                tenant_id=request.identity.tenant_id,
                request_id=request.request_id,
            )

            if existing is None:
                raise ResearchNotFoundError()

            return self._existing_response(
                request=request,
                existing=existing,
                payload_hash=payload_hash,
            )

    async def execute(
        self,
        request: StartResearchDTO,
    ) -> StartResearchResponseDTO:
        """Принимает новое или возвращает существующее исследование."""
        try:
            async with asyncio.timeout(
                self._config.operation_timeout_seconds,
            ):
                try:
                    return await self._execute(request)
                except ResearchDuplicateRequestError:
                    # Исходный Unit of Work уже завершён.
                    # Повторная проверка выполняется в новой транзакции.
                    return await self._resolve_duplicate_request(
                        request,
                    )

        except TimeoutError as exc:
            raise DeadlineExceededError() from exc
