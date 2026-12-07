from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from ai.v1 import ai_execution_pb2

from src.application.schemas.claim_research import (
    ClaimResearchResponseDTO,
)
from src.application.schemas.heartbeat import (
    HeartbeatBatchResponseDTO,
    HeartbeatResultDTO,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import UnauthenticatedError
from src.domain.security.identity import ServiceIdentity
from src.presentation.grpc.interceptors.execution_context import (
    ExecutionRequestContext,
    bind_execution_request_context,
)
from src.presentation.grpc.servicers.ai_execution import (
    AIExecutionServicer,
)


@pytest.fixture
def security_context():
    """Создаёт подтверждённую identity Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-test",
        ),
        worker_id="worker-test",
    )


@pytest.fixture
def execution_context(security_context):
    """Создаёт контекст внутреннего RPC."""
    return ExecutionRequestContext(
        worker_id="worker-test",
        rpc_method=("/ai.v1.AIExecutionService/ClaimResearch"),
        security_context=security_context,
    )


@pytest.fixture
def claim_service():
    """Создаёт тестовый Claim Use Case."""
    service = Mock()

    service.execute = AsyncMock(
        return_value=ClaimResearchResponseDTO(
            assignments=(),
            execution_contexts=(),
            finalized=True,
        ),
    )

    return service


@pytest.fixture
def heartbeat_service():
    """Создаёт тестовый Heartbeat Use Case."""
    service = Mock()

    service.execute = AsyncMock()

    return service


@pytest.fixture
def servicer(
    claim_service,
    heartbeat_service,
):
    """Создаёт внутренний gRPC Servicer."""
    return AIExecutionServicer(
        claim_research=claim_service,
        heartbeat_batch=heartbeat_service,
    )


@pytest.mark.asyncio
async def test_claim_calls_application_service(
    servicer,
    claim_service,
    execution_context,
    security_context,
):
    """Передаёт DTO и доверенную identity в Claim Use Case."""
    request_id = uuid4()

    request = ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=str(request_id),
        max_n=5,
        wait_ms=5000,
    )

    with bind_execution_request_context(
        execution_context,
    ):
        result = await servicer.ClaimResearch(
            request,
            Mock(),
        )

    claim_service.execute.assert_awaited_once()

    call = claim_service.execute.await_args

    command = call.args[0]

    assert command.worker_id == "worker-test"

    assert command.claim_request_id == request_id

    assert command.max_n == 5

    assert command.wait_ms == 5000

    assert call.kwargs["security_context"] is security_context

    assert result.finalized

    assert not result.assignments


@pytest.mark.asyncio
async def test_claim_requires_execution_context(
    servicer,
    claim_service,
):
    """Не выполняет Claim без доверенного контекста."""
    request = ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=str(uuid4()),
        max_n=1,
    )

    with pytest.raises(UnauthenticatedError):
        await servicer.ClaimResearch(
            request,
            Mock(),
        )

    claim_service.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_heartbeat_calls_application_service(
    servicer,
    heartbeat_service,
    execution_context,
    security_context,
):
    """Передаёт пакет Lease в Heartbeat Use Case."""
    run_id = uuid4()

    heartbeat_service.execute.return_value = HeartbeatBatchResponseDTO(
        results=(
            HeartbeatResultDTO(
                run_id=run_id,
                tenant_id=125,
                fence=2,
                status=LeaseHeartbeatStatus.LEASE_LOST,
            ),
        ),
    )

    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
        items=[
            ai_execution_pb2.HeartbeatItem(
                run_id=str(run_id),
                tenant_id="125",
                fence=2,
            ),
        ],
    )

    with bind_execution_request_context(
        execution_context,
    ):
        result = await servicer.HeartbeatBatch(
            request,
            Mock(),
        )

    heartbeat_service.execute.assert_awaited_once()

    call = heartbeat_service.execute.await_args

    command = call.args[0]

    assert command.worker_id == "worker-test"

    assert command.items[0].run_id == run_id

    assert command.items[0].tenant_id == 125

    assert command.items[0].fence == 2

    assert call.kwargs["security_context"] is security_context

    assert len(result.results) == 1

    assert result.results[0].status == (ai_execution_pb2.HEARTBEAT_STATUS_LEASE_LOST)


@pytest.mark.asyncio
async def test_heartbeat_requires_execution_context(
    servicer,
    heartbeat_service,
):
    """Не выполняет Heartbeat без доверенного контекста."""
    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
    )

    with pytest.raises(UnauthenticatedError):
        await servicer.HeartbeatBatch(
            request,
            Mock(),
        )

    heartbeat_service.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_claim_propagates_application_error(
    servicer,
    claim_service,
    execution_context,
):
    """Передаёт исключение централизованному Error Mapper."""
    claim_service.execute.side_effect = TimeoutError()

    request = ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=str(uuid4()),
        max_n=1,
    )

    with (
        bind_execution_request_context(
            execution_context,
        ),
        pytest.raises(TimeoutError),
    ):
        await servicer.ClaimResearch(
            request,
            Mock(),
        )
