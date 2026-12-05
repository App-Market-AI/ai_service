import asyncio
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

from src.core import settings
from src.domain.research.errors import (
    DeadlineExceededError,
    IdempotencyConflictError,
    InternalError,
    ResearchNotFoundError,
    ResourceExhaustedError,
    ServiceUnavailableError,
)
from src.domain.research.validation import ResearchValidationError
from src.presentation.grpc.server import GrpcServer
from src.presentation.grpc.servicers import AIService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


class ErrorTestServicer(AIService):
    """Тестовый Servicer для проверки обработки исключений."""

    def __init__(self) -> None:
        self.error: Exception | None = None

        self.stream_started = asyncio.Event()

        self.stream_closed = asyncio.Event()

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.StartResearchResponse:
        """Возвращает результат или тестовое исключение."""
        if self.error is not None:
            raise self.error

        return ai_service_pb2.StartResearchResponse(
            run_id=str(uuid4()),
            status=ai_service_pb2.ACCEPTED,
        )

    async def WatchRun(
        self,
        request: ai_service_pb2.WatchRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[ai_service_pb2.RunEvent]:
        """Проверяет обработку ошибок server-side streaming."""
        try:
            self.stream_started.set()

            yield ai_service_pb2.RunEvent(
                run_id=request.run_id,
                seq=1,
                type="test_event",
            )

            if self.error is not None:
                raise self.error

            await asyncio.sleep(60)

        finally:
            self.stream_closed.set()


@pytest.fixture
def servicer():
    """Создаёт тестовый Servicer."""
    return ErrorTestServicer()


@pytest_asyncio.fixture
async def channel(servicer):
    """Запускает изолированный gRPC Server."""
    config = settings.model_copy(
        update={
            "APP_ENV": "testing",
            "GRPC_REFLECTION_ENABLED": False,
            "GRPC_LOGGING_INTERCEPTOR_ENABLED": True,
            "GRPC_SHUTDOWN_GRACE": 0.1,
        },
    )

    server = GrpcServer(
        servicer,
        config=config,
        readiness_probe=AsyncMock(
            return_value=True,
        ),
        address="127.0.0.1:0",
    )

    await server.start()

    try:
        async with grpc.aio.insecure_channel(
            f"127.0.0.1:{server.bound_port}",
        ) as channel:
            await asyncio.wait_for(
                channel.channel_ready(),
                timeout=2,
            )

            yield channel

    finally:
        await server.stop()


def create_start_request():
    """Создаёт запрос с корректной identity."""
    return ai_service_pb2.StartResearchRequest(
        request_id=str(uuid4()),
        tenant_id="125",
        user_id="408",
        query="Analyze Spotify",
    )


@pytest.mark.parametrize(
    ("error", "status_code", "error_code"),
    [
        (
            ResearchNotFoundError(),
            grpc.StatusCode.NOT_FOUND,
            "research_not_found",
        ),
        (
            ResourceExhaustedError(),
            grpc.StatusCode.RESOURCE_EXHAUSTED,
            "resource_exhausted",
        ),
        (
            ServiceUnavailableError(),
            grpc.StatusCode.UNAVAILABLE,
            "service_unavailable",
        ),
        (
            DeadlineExceededError(),
            grpc.StatusCode.DEADLINE_EXCEEDED,
            "deadline_exceeded",
        ),
        (
            IdempotencyConflictError(),
            grpc.StatusCode.INVALID_ARGUMENT,
            "idempotency_conflict",
        ),
        (
            InternalError(),
            grpc.StatusCode.INTERNAL,
            "internal_error",
        ),
        (
            RuntimeError("secret internal error"),
            grpc.StatusCode.INTERNAL,
            "internal_error",
        ),
    ],
)
async def test_real_grpc_error_mapping(
    channel,
    servicer,
    error,
    status_code,
    error_code,
):
    """Проверяет реальные транспортные статусы."""
    servicer.error = error

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_start_request(),
            timeout=2,
        )

    assert exc.value.code() == status_code

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == error_code


async def test_real_identity_error_mapping(channel):
    """Проверяет mapping ошибки RequestContextInterceptor."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert exc.value.details() == "Invalid tenant_id"

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == "invalid_identity"


async def test_real_validation_error_mapping(
    channel,
    servicer,
):
    """Проверяет mapping ошибки валидации C-03."""
    servicer.error = ResearchValidationError(
        "query",
        "must not be empty",
    )

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_start_request(),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert exc.value.details() == ("Invalid query: must not be empty")

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == "validation_error"


async def test_real_retry_after(
    channel,
    servicer,
):
    """Проверяет передачу retry-after через gRPC."""
    servicer.error = ResourceExhaustedError(
        retry_after_seconds=5,
    )

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    correlation_id = str(uuid4())

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_start_request(),
            metadata=(
                (
                    "x-correlation-id",
                    correlation_id,
                ),
            ),
            timeout=2,
        )

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["retry-after"] == "5"

    assert metadata["x-correlation-id"] == correlation_id


@pytest.mark.parametrize(
    "secret",
    [
        "postgresql://admin:secret@database",
        "SELECT * FROM private_users",
        "Bearer secret-token",
        "sk-private-api-key",
    ],
)
async def test_internal_details_not_exposed(
    channel,
    servicer,
    secret,
):
    """Проверяет отсутствие утечки внутренних данных."""
    servicer.error = RuntimeError(secret)

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_start_request(),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INTERNAL

    assert exc.value.details() == "Internal service error"

    metadata = dict(exc.value.trailing_metadata() or ())

    assert secret not in str(metadata)

    assert secret not in exc.value.details()


async def test_successful_rpc_is_not_modified(
    channel,
):
    """Проверяет сохранение успешного ответа."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    response = await stub.StartResearch(
        create_start_request(),
        timeout=2,
    )

    assert response.status == ai_service_pb2.ACCEPTED

    assert response.run_id


async def test_stream_error_mapping(
    channel,
    servicer,
):
    """Проверяет mapping ошибки после отправки первого события."""
    servicer.error = ServiceUnavailableError(
        retry_after_seconds=2,
    )

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    try:
        event = await call.read()

        assert event.seq == 1

        with pytest.raises(grpc.aio.AioRpcError) as exc:
            await call.read()

        assert exc.value.code() == grpc.StatusCode.UNAVAILABLE

        metadata = dict(exc.value.trailing_metadata() or ())

        assert metadata["retry-after"] == "2"

        assert servicer.stream_closed.is_set()

    finally:
        call.cancel()


async def test_stream_cancellation(
    channel,
    servicer,
):
    """Проверяет корректную отмену реального gRPC стрима."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
        ),
        timeout=5,
    )

    try:
        event = await call.read()

        assert event.seq == 1

        await asyncio.wait_for(
            servicer.stream_started.wait(),
            timeout=1,
        )

        call.cancel()

        await asyncio.wait_for(
            servicer.stream_closed.wait(),
            timeout=2,
        )

        assert await call.code() == grpc.StatusCode.CANCELLED

    finally:
        call.cancel()
