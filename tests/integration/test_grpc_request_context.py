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
from src.presentation.grpc.interceptors import (
    get_request_context,
)
from src.presentation.grpc.server import GrpcServer
from src.presentation.grpc.servicers import AIService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


class IdentityTestServicer(AIService):
    """Тестовый Servicer для проверки Request Context."""

    def __init__(self) -> None:
        self.calls = 0

    async def StartResearch(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.StartResearchResponse:
        """Проверяет доступность identity в обработчике."""
        self.calls += 1

        await asyncio.sleep(0.01)

        identity = get_request_context()

        return ai_service_pb2.StartResearchResponse(
            run_id=(f"{identity.tenant_id}:{identity.user_id}"),
            status=ai_service_pb2.ACCEPTED,
        )

    async def GetRun(
        self,
        request: ai_service_pb2.GetRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.GetRunResponse:
        """Проверяет контекст получения исследования."""
        self.calls += 1

        request_context = get_request_context()

        return ai_service_pb2.GetRunResponse(
            run=ai_service_pb2.ResearchRun(
                run_id=str(request_context.run_id),
                status=ai_service_pb2.RUNNING,
            ),
        )

    async def CancelRun(
        self,
        request: ai_service_pb2.CancelRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> ai_service_pb2.CancelRunResponse:
        """Проверяет контекст отмены исследования."""
        self.calls += 1

        get_request_context()

        return ai_service_pb2.CancelRunResponse(
            status=ai_service_pb2.RUNNING,
            cancel_requested=True,
        )

    async def WatchRun(
        self,
        request: ai_service_pb2.WatchRunRequest,
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[ai_service_pb2.RunEvent]:
        """Проверяет сохранение identity во время streaming RPC."""
        self.calls += 1

        for seq in range(1, 4):
            await asyncio.sleep(0.01)

            request_context = get_request_context()

            yield ai_service_pb2.RunEvent(
                run_id=str(request_context.run_id),
                seq=seq,
                type="test_event",
                payload_json=(f'{{"tenant_id":{request_context.tenant_id}}}'),
            )


@pytest.fixture
def servicer() -> IdentityTestServicer:
    """Создаёт тестовый AI Service."""
    return IdentityTestServicer()


@pytest_asyncio.fixture
async def channel(
    servicer: IdentityTestServicer,
):
    """Запускает настоящий AI gRPC Server."""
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
        readiness_probe=AsyncMock(return_value=True),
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


async def test_valid_start_research_identity(
    channel,
    servicer,
) -> None:
    """Проверяет передачу identity в StartResearch."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    response = await stub.StartResearch(
        ai_service_pb2.StartResearchRequest(
            request_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
            query="Analyze Spotify",
        ),
        timeout=2,
    )

    assert response.run_id == "125:408"

    assert servicer.calls == 1


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        ("", "408"),
        ("125", ""),
        ("0", "408"),
        ("125", "0"),
        ("-1", "408"),
        ("125", "-1"),
        ("invalid", "408"),
        ("125", "invalid"),
        ("00125", "408"),
        ("9223372036854775808", "408"),
    ],
)
async def test_invalid_identity_rejected(
    channel,
    servicer,
    tenant_id,
    user_id,
) -> None:
    """Проверяет отклонение запроса до входа в Handler."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                tenant_id=tenant_id,
                user_id=user_id,
                query="Analyze Spotify",
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert servicer.calls == 0


async def test_missing_request_id(
    channel,
    servicer,
) -> None:
    """Проверяет отклонение отсутствующего request_id."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                tenant_id="125",
                user_id="408",
                query="Analyze Spotify",
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert servicer.calls == 0


async def test_valid_get_run(
    channel,
    servicer,
) -> None:
    """Проверяет контекст GetRun."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    run_id = str(uuid4())

    response = await stub.GetRun(
        ai_service_pb2.GetRunRequest(
            run_id=run_id,
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    assert response.run.run_id == run_id

    assert servicer.calls == 1


async def test_valid_cancel_run(
    channel,
    servicer,
) -> None:
    """Проверяет контекст CancelRun."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    response = await stub.CancelRun(
        ai_service_pb2.CancelRunRequest(
            run_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    assert response.cancel_requested

    assert servicer.calls == 1


@pytest.mark.parametrize(
    ("method_name", "request_class"),
    [
        (
            "GetRun",
            ai_service_pb2.GetRunRequest,
        ),
        (
            "CancelRun",
            ai_service_pb2.CancelRunRequest,
        ),
    ],
)
async def test_invalid_run_id(
    channel,
    servicer,
    method_name,
    request_class,
) -> None:
    """Проверяет отклонение некорректного run_id."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    rpc = getattr(
        stub,
        method_name,
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await rpc(
            request_class(
                run_id="invalid",
                tenant_id="125",
                user_id="408",
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert servicer.calls == 0


async def test_watch_run_context(
    channel,
    servicer,
) -> None:
    """Проверяет сохранение контекста на протяжении стрима."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    run_id = str(uuid4())

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=run_id,
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    events = [event async for event in call]

    assert [event.seq for event in events] == [1, 2, 3]

    assert all(event.run_id == run_id for event in events)

    assert all(event.payload_json == '{"tenant_id":125}' for event in events)

    assert servicer.calls == 1


async def test_watch_run_invalid_identity(
    channel,
    servicer,
) -> None:
    """Проверяет отклонение невалидного streaming RPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(uuid4()),
            tenant_id="0",
            user_id="408",
        ),
        timeout=2,
    )

    try:
        with pytest.raises(grpc.aio.AioRpcError) as exc:
            await call.read()

        assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

        assert servicer.calls == 0

    finally:
        call.cancel()


async def test_metadata_cannot_override_identity(
    channel,
) -> None:
    """Проверяет невозможность подмены body через metadata."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    response = await stub.StartResearch(
        ai_service_pb2.StartResearchRequest(
            request_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
            query="Analyze Spotify",
        ),
        metadata=(
            ("x-tenant-id", "999"),
            ("x-user-id", "999"),
        ),
        timeout=2,
    )

    assert response.run_id == "125:408"


async def test_metadata_cannot_replace_missing_identity(
    channel,
    servicer,
) -> None:
    """Проверяет отклонение отсутствующей body identity."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                query="Analyze Spotify",
            ),
            metadata=(
                ("x-tenant-id", "125"),
                ("x-user-id", "408"),
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert servicer.calls == 0


async def test_concurrent_identity_isolation(
    channel,
) -> None:
    """Проверяет изоляцию identity настоящих конкурентных RPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    async def execute(
        tenant_id: int,
    ) -> str:
        response = await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                tenant_id=str(tenant_id),
                user_id=str(tenant_id + 100),
                query="Analyze Spotify",
            ),
            timeout=3,
        )

        return str(response.run_id)

    results = await asyncio.gather(*(execute(index) for index in range(1, 51)))

    assert results == [f"{index}:{index + 100}" for index in range(1, 51)]
