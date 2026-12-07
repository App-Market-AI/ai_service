from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
)

import grpc
from src.application.use_cases.claim_research import (
    ClaimResearchService,
)
from src.application.use_cases.complete_research import (
    CompleteResearchUseCase,
)
from src.application.use_cases.fail_research import (
    FailResearchUseCase,
)
from src.application.use_cases.heartbeat_batch import (
    HeartbeatBatchService,
)
from src.domain.research.errors import (
    ServiceUnavailableError,
)
from src.domain.research.finalization_errors import (
    FinalizationError,
)
from src.domain.security.enums import SecurityPermission
from src.domain.security.policy import SecurityPolicy
from src.presentation.grpc.interceptors.execution_context import (
    get_execution_request_context,
)
from src.presentation.grpc.mappers.execution_request import (
    ExecutionRequestMapper,
)
from src.presentation.grpc.mappers.execution_response import (
    ExecutionResponseMapper,
)
from src.presentation.grpc.mappers.finalization_errors import (
    FinalizationErrorMapper,
)
from src.presentation.grpc.mappers.finalization_request import (
    FinalizationRequestMapper,
)
from src.presentation.grpc.mappers.finalization_response import (
    FinalizationResponseMapper,
)


class AIExecutionServicer(
    ai_execution_pb2_grpc.AIExecutionServiceServicer,
):
    """Предоставляет внутренний API выполнения исследований."""

    def __init__(
        self,
        *,
        claim_research: ClaimResearchService,
        heartbeat_batch: HeartbeatBatchService,
        complete_research: CompleteResearchUseCase | None = None,
        fail_research: FailResearchUseCase | None = None,
    ) -> None:
        self._claim_research = claim_research

        self._heartbeat_batch = heartbeat_batch

        self._complete_research = complete_research

        self._fail_research = fail_research

    @staticmethod
    def _authorize_finalization(
        *,
        requested_worker_id: str,
    ) -> None:
        """Проверяет полномочия Worker на финализацию исследования."""
        execution_context = get_execution_request_context()

        security_context = execution_context.security_context

        SecurityPolicy.ensure_permission(
            security_context,
            SecurityPermission.FINALIZE_RESEARCH,
        )

        SecurityPolicy.ensure_worker_identity(
            security_context,
            requested_worker_id,
        )

    async def ClaimResearch(
        self,
        request: ai_execution_pb2.ClaimResearchRequest,
        context: grpc.aio.ServicerContext[
            ai_execution_pb2.ClaimResearchRequest,
            ai_execution_pb2.ClaimResearchResponse,
        ],
    ) -> ai_execution_pb2.ClaimResearchResponse:
        """Транзакционно назначает исследования Worker."""
        execution_context = get_execution_request_context()

        command = ExecutionRequestMapper.map_claim_research(
            request,
        )

        result = await self._claim_research.execute(
            command,
            security_context=execution_context.security_context,
        )

        return ExecutionResponseMapper.map_claim_research(
            result,
        )

    async def HeartbeatBatch(
        self,
        request: ai_execution_pb2.HeartbeatBatchRequest,
        context: grpc.aio.ServicerContext[
            ai_execution_pb2.HeartbeatBatchRequest,
            ai_execution_pb2.HeartbeatBatchResponse,
        ],
    ) -> ai_execution_pb2.HeartbeatBatchResponse:
        """Пакетно продлевает Lease назначенных исследований."""
        execution_context = get_execution_request_context()

        command = ExecutionRequestMapper.map_heartbeat_batch(
            request,
        )

        result = await self._heartbeat_batch.execute(
            command,
            security_context=execution_context.security_context,
        )

        return ExecutionResponseMapper.map_heartbeat_batch(
            result,
        )

    async def CompleteResearch(
        self,
        request: ai_execution_pb2.CompleteResearchRequest,
        context: grpc.aio.ServicerContext[
            ai_execution_pb2.CompleteResearchRequest,
            ai_execution_pb2.CompleteResearchResponse,
        ],
    ) -> ai_execution_pb2.CompleteResearchResponse:
        """Атомарно завершает исследование с результатом."""
        # Требуем доверенный контекст до обработки входного payload.
        get_execution_request_context()

        command = FinalizationRequestMapper.map_complete_research(
            request,
        )

        self._authorize_finalization(
            requested_worker_id=command.context.worker_id,
        )

        service = self._complete_research

        if service is None:
            raise ServiceUnavailableError(
                "Finalization service is unavailable",
            )

        try:
            result = await service.execute(
                request=command,
            )

        except FinalizationError as error:
            raise FinalizationErrorMapper.map_error(
                error,
            ) from error

        return FinalizationResponseMapper.map_complete_research(
            result,
        )

    async def FailResearch(
        self,
        request: ai_execution_pb2.FailResearchRequest,
        context: grpc.aio.ServicerContext[
            ai_execution_pb2.FailResearchRequest,
            ai_execution_pb2.FailResearchResponse,
        ],
    ) -> ai_execution_pb2.FailResearchResponse:
        """Атомарно завершает исследование с ошибкой."""
        get_execution_request_context()

        command = FinalizationRequestMapper.map_fail_research(
            request,
        )

        self._authorize_finalization(
            requested_worker_id=command.context.worker_id,
        )

        service = self._fail_research

        if service is None:
            raise ServiceUnavailableError(
                "Finalization service is unavailable",
            )

        try:
            result = await service.execute(
                request=command,
            )

        except FinalizationError as error:
            raise FinalizationErrorMapper.map_error(
                error,
            ) from error

        return FinalizationResponseMapper.map_fail_research(
            result,
        )
