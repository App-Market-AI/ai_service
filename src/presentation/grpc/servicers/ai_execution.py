from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
)

import grpc
from src.application.use_cases.claim_research import (
    ClaimResearchService,
)
from src.application.use_cases.heartbeat_batch import (
    HeartbeatBatchService,
)
from src.presentation.grpc.interceptors.execution_context import (
    get_execution_request_context,
)
from src.presentation.grpc.mappers.execution_request import (
    ExecutionRequestMapper,
)
from src.presentation.grpc.mappers.execution_response import (
    ExecutionResponseMapper,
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
    ) -> None:
        self._claim_research = claim_research

        self._heartbeat_batch = heartbeat_batch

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
            security_context=(execution_context.security_context),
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
            security_context=(execution_context.security_context),
        )

        return ExecutionResponseMapper.map_heartbeat_batch(
            result,
        )
