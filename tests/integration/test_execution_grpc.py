from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
)

from src.application.schemas.claim_research import (
    ClaimResearchResponseDTO,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.identity import ServiceIdentity
from src.presentation.grpc.interceptors import (
    ErrorMappingInterceptor,
    RequestContextInterceptor,
)
from src.presentation.grpc.interceptors.execution_context import (
    ExecutionContextInterceptor,
)
from src.presentation.grpc.servicers.ai_execution import (
    AIExecutionServicer,
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def execution_grpc():
    """Запускает тестовый Execution API с цепочкой Interceptors."""
    security_context = SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-test",
        ),
        worker_id="worker-test",
    )

    validator = Mock()

    validator.authenticate.return_value.context = security_context

    claim_service = Mock()

    claim_service.execute = AsyncMock(
        return_value=ClaimResearchResponseDTO(
            assignments=(),
            finalized=True,
        ),
    )

    heartbeat_service = Mock()

    heartbeat_service.execute = AsyncMock()

    servicer = AIExecutionServicer(
        claim_research=claim_service,
        heartbeat_batch=heartbeat_service,
    )

    server = grpc.aio.server(
        interceptors=(
            ErrorMappingInterceptor(),
            RequestContextInterceptor(
                token_validator=validator,
            ),
            ExecutionContextInterceptor(
                token_validator=validator,
            ),
        ),
    )

    ai_execution_pb2_grpc.add_AIExecutionServiceServicer_to_server(
        servicer,
        server,
    )

    port = server.add_insecure_port(
        "127.0.0.1:0",
    )

    assert port > 0

    await server.start()

    try:
        async with grpc.aio.insecure_channel(
            f"127.0.0.1:{port}",
        ) as channel:
            stub = ai_execution_pb2_grpc.AIExecutionServiceStub(
                channel,
            )

            yield stub, claim_service

    finally:
        await server.stop(grace=0)


def build_claim_request(
    worker_id: str = "worker-test",
    max_n: int = 1,
):
    """Формирует тестовый Claim Request."""
    return ai_execution_pb2.ClaimResearchRequest(
        worker_id=worker_id,
        claim_request_id=str(uuid4()),
        max_n=max_n,
        wait_ms=0,
    )


AUTH_METADATA = (
    (
        "authorization",
        "Bearer test-token",
    ),
)


async def test_execution_claim_over_grpc(
    execution_grpc,
):
    """Выполняет Claim через настоящий gRPC transport."""
    stub, claim_service = execution_grpc

    result = await stub.ClaimResearch(
        build_claim_request(),
        metadata=AUTH_METADATA,
        timeout=5,
    )

    assert result.finalized

    claim_service.execute.assert_awaited_once()


async def test_execution_grpc_requires_token(
    execution_grpc,
):
    """Возвращает UNAUTHENTICATED при отсутствии токена."""
    stub, claim_service = execution_grpc

    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await stub.ClaimResearch(
            build_claim_request(),
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.UNAUTHENTICATED)

    claim_service.execute.assert_not_awaited()


async def test_execution_grpc_rejects_foreign_worker(
    execution_grpc,
):
    """Возвращает PERMISSION_DENIED для чужой identity."""
    stub, claim_service = execution_grpc

    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await stub.ClaimResearch(
            build_claim_request(
                worker_id="worker-foreign",
            ),
            metadata=AUTH_METADATA,
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.PERMISSION_DENIED)

    claim_service.execute.assert_not_awaited()


async def test_execution_grpc_rejects_invalid_claim(
    execution_grpc,
):
    """Возвращает INVALID_ARGUMENT для неверной команды."""
    stub, claim_service = execution_grpc

    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await stub.ClaimResearch(
            build_claim_request(
                max_n=0,
            ),
            metadata=AUTH_METADATA,
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.INVALID_ARGUMENT)

    claim_service.execute.assert_not_awaited()
