import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)
from grpc_health.v1 import (
    health_pb2,
    health_pb2_grpc,
)
from grpc_reflection.v1alpha import (
    reflection_pb2,
    reflection_pb2_grpc,
)

from src.core import settings
from src.presentation.grpc.server import GrpcServer
from src.presentation.grpc.servicers import AIService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


@pytest.fixture
def probe():
    """Создаёт управляемую проверку инфраструктуры."""
    return AsyncMock(
        return_value=True,
    )


@pytest.fixture
def grpc_config():
    """Создаёт конфигурацию для интеграционного тестирования."""
    return settings.model_copy(
        update={
            "APP_ENV": "testing",
            "GRPC_REFLECTION_ENABLED": True,
            "GRPC_LOGGING_INTERCEPTOR_ENABLED": True,
            "GRPC_HEALTH_CHECK_INTERVAL_SECONDS": 0.05,
            "GRPC_HEALTH_CHECK_TIMEOUT_SECONDS": 0.1,
            "GRPC_HEALTH_CHECK_FAILURE_THRESHOLD": 1,
            "GRPC_HEALTH_CHECK_SUCCESS_THRESHOLD": 1,
            "GRPC_SHUTDOWN_GRACE": 0.1,
        },
    )


@pytest_asyncio.fixture
async def grpc_server(grpc_config, probe):
    """Запускает настоящий gRPC Server на свободном порту."""
    server = GrpcServer(
        AIService(),
        config=grpc_config,
        readiness_probe=probe,
        address="127.0.0.1:0",
    )

    await server.start()

    try:
        yield server

    finally:
        await server.stop()


@pytest_asyncio.fixture
async def channel(grpc_server):
    """Создаёт канал к тестовому gRPC Server."""
    async with grpc.aio.insecure_channel(
        f"127.0.0.1:{grpc_server.bound_port}",
    ) as channel:
        await asyncio.wait_for(
            channel.channel_ready(),
            timeout=2,
        )

        yield channel


async def get_health(
    channel,
    service: str,
) -> int:
    """Получает состояние указанного health-сервиса."""
    stub = health_pb2_grpc.HealthStub(
        channel,
    )

    response = await stub.Check(
        health_pb2.HealthCheckRequest(
            service=service,
        ),
        timeout=1,
    )

    return response.status


@pytest.mark.parametrize(
    "service",
    [
        "",
        "liveness",
        "readiness",
        "ai.v1.AIService",
    ],
)
async def test_health_serving(channel, service):
    """Проверяет зарегистрированные health endpoints."""
    status = await get_health(
        channel,
        service,
    )

    assert status == health_pb2.HealthCheckResponse.SERVING


async def test_unknown_health_service(channel):
    """Проверяет запрос неизвестного health-сервиса."""
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await get_health(
            channel,
            "unknown.service",
        )

    assert exc.value.code() == grpc.StatusCode.NOT_FOUND


async def test_start_research_missing_identity(channel):
    """Проверяет отклонение запроса без обязательной identity."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(),
            timeout=1,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT
    assert exc.value.details() == "Invalid tenant_id"


async def test_readiness_failure(
    channel,
    probe,
):
    """Проверяет отказ зависимости через настоящий gRPC Health."""
    probe.return_value = False

    async with asyncio.timeout(2):
        while True:
            status = await get_health(
                channel,
                "readiness",
            )

            if status == health_pb2.HealthCheckResponse.NOT_SERVING:
                break

            await asyncio.sleep(0.02)

    assert (
        await get_health(channel, "liveness") == health_pb2.HealthCheckResponse.SERVING
    )

    assert (
        await get_health(channel, "ai.v1.AIService")
        == health_pb2.HealthCheckResponse.NOT_SERVING
    )


async def test_readiness_recovery(
    channel,
    probe,
):
    """Проверяет восстановление readiness после отказа."""
    probe.return_value = False

    async with asyncio.timeout(2):
        while True:
            status = await get_health(
                channel,
                "readiness",
            )

            if status == health_pb2.HealthCheckResponse.NOT_SERVING:
                break

            await asyncio.sleep(0.02)

    probe.return_value = True

    async with asyncio.timeout(2):
        while True:
            status = await get_health(
                channel,
                "readiness",
            )

            if status == health_pb2.HealthCheckResponse.SERVING:
                break

            await asyncio.sleep(0.02)


async def test_reflection(channel):
    """Проверяет доступность зарегистрированных gRPC-сервисов."""
    stub = reflection_pb2_grpc.ServerReflectionStub(
        channel,
    )

    async def requests():
        yield (
            reflection_pb2.ServerReflectionRequest(
                list_services="",
            )
        )

    call = stub.ServerReflectionInfo(
        requests(),
        timeout=2,
    )

    try:
        response = await call.read()

        assert response is not grpc.aio.EOF

        services = {
            service.name for service in (response.list_services_response.service)
        }

        assert "ai.v1.AIService" in services

        assert "grpc.health.v1.Health" in services

    finally:
        call.cancel()


async def test_health_watch(channel):
    """Проверяет настоящий server-streaming Health RPC."""
    stub = health_pb2_grpc.HealthStub(
        channel,
    )

    call = stub.Watch(
        health_pb2.HealthCheckRequest(
            service="readiness",
        ),
        timeout=2,
    )

    try:
        response = await call.read()

        assert response.status == health_pb2.HealthCheckResponse.SERVING

    finally:
        call.cancel()


async def test_server_start_is_idempotent(grpc_server):
    """Проверяет отсутствие повторного запуска сервера."""
    original_server = grpc_server.server

    original_port = grpc_server.bound_port

    await grpc_server.start()

    assert grpc_server.server is original_server

    assert grpc_server.bound_port == original_port


async def test_server_stop_is_idempotent(grpc_server):
    """Проверяет повторную остановку."""
    await grpc_server.stop()

    await grpc_server.stop()

    assert not grpc_server.initialized


async def test_server_restart(grpc_server):
    """Проверяет создание нового сервера после остановки."""
    await grpc_server.stop()

    assert not grpc_server.initialized

    await grpc_server.start()

    assert grpc_server.initialized

    async with grpc.aio.insecure_channel(
        f"127.0.0.1:{grpc_server.bound_port}",
    ) as channel:
        assert (
            await get_health(channel, "readiness")
            == health_pb2.HealthCheckResponse.SERVING
        )


async def test_concurrent_server_start(
    grpc_config,
    probe,
):
    """Проверяет конкурентный запуск одного экземпляра."""
    server = GrpcServer(
        AIService(),
        config=grpc_config,
        readiness_probe=probe,
        address="127.0.0.1:0",
    )

    try:
        await asyncio.gather(
            server.start(),
            server.start(),
            server.start(),
        )

        assert server.initialized

        assert server.bound_port > 0

    finally:
        await server.stop()


async def test_reflection_disabled(
    grpc_config,
    probe,
):
    """Проверяет отключение reflection."""
    config = grpc_config.model_copy(
        update={
            "GRPC_REFLECTION_ENABLED": False,
        },
    )

    server = GrpcServer(
        AIService(),
        config=config,
        readiness_probe=probe,
        address="127.0.0.1:0",
    )

    await server.start()

    try:
        async with grpc.aio.insecure_channel(
            f"127.0.0.1:{server.bound_port}",
        ) as channel:
            stub = reflection_pb2_grpc.ServerReflectionStub(
                channel,
            )

            async def requests():
                yield (
                    reflection_pb2.ServerReflectionRequest(
                        list_services="",
                    )
                )

            call = stub.ServerReflectionInfo(
                requests(),
                timeout=1,
            )

            try:
                with pytest.raises(
                    grpc.aio.AioRpcError,
                ) as exc:
                    await call.read()

                assert exc.value.code() == grpc.StatusCode.UNIMPLEMENTED

            finally:
                call.cancel()

    finally:
        await server.stop()


@pytest.mark.parametrize(
    "method_name",
    [
        "StartResearch",
        "GetRun",
        "CancelRun",
    ],
)
async def test_unimplemented_unary_methods(
    channel,
    method_name,
):
    """Проверяет регистрацию нереализованных RPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(
        channel,
    )

    requests = {
        "StartResearch": (
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                query="Analyze Spotify",
                tenant_id="125",
                user_id="408",
            )
        ),
        "GetRun": (
            ai_service_pb2.GetRunRequest(
                run_id=str(uuid4()),
                tenant_id="125",
                user_id="408",
            )
        ),
        "CancelRun": (
            ai_service_pb2.CancelRunRequest(
                run_id=str(uuid4()),
                tenant_id="125",
                user_id="408",
            )
        ),
    }

    rpc = getattr(
        stub,
        method_name,
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await rpc(
            requests[method_name],
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.UNIMPLEMENTED


async def test_watch_run_unimplemented(channel):
    """Проверяет регистрацию streaming RPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(
        channel,
    )

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    try:
        with pytest.raises(grpc.aio.AioRpcError) as exc:
            await call.read()

        assert exc.value.code() == grpc.StatusCode.UNIMPLEMENTED

    finally:
        call.cancel()


@pytest.mark.parametrize(
    "query",
    [
        "",
        " ",
        "\n\t",
        "a" * 10_001,
        "Spotify\x00",
    ],
)
async def test_invalid_research_query(
    channel,
    query,
):
    """Проверяет отклонение невалидного query через gRPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                tenant_id="125",
                user_id="408",
                query=query,
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT


@pytest.mark.parametrize(
    "limits",
    [
        ai_service_pb2.Limits(
            max_cost_usd="NaN",
        ),
        ai_service_pb2.Limits(
            max_cost_usd="-0.05",
        ),
        ai_service_pb2.Limits(
            max_cost_usd="1000000",
        ),
        ai_service_pb2.Limits(
            deadline_seconds=0,
        ),
        ai_service_pb2.Limits(
            deadline_seconds=2**32 - 1,
        ),
        ai_service_pb2.Limits(
            max_tool_calls=2**32 - 1,
        ),
        ai_service_pb2.Limits(
            max_total_tokens=2**64 - 1,
        ),
    ],
)
async def test_invalid_research_limits(
    channel,
    limits,
):
    """Проверяет отклонение невалидных Limits через gRPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                tenant_id="125",
                user_id="408",
                query="Analyze Spotify",
                limits=limits,
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT


async def test_research_explicit_zero_limits(
    channel,
):
    """Проверяет допустимость нулевого бюджета и tool limit."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            ai_service_pb2.StartResearchRequest(
                request_id=str(uuid4()),
                tenant_id="125",
                user_id="408",
                query="Analyze Spotify",
                limits=ai_service_pb2.Limits(
                    max_cost_usd="0",
                    max_tool_calls=0,
                    max_total_tokens=0,
                ),
            ),
            timeout=2,
        )

    # Запрос прошёл валидацию, но Use Case ещё не реализован.
    assert exc.value.code() == grpc.StatusCode.UNIMPLEMENTED


async def test_invalid_watch_cursor(
    channel,
):
    """Проверяет отклонение отрицательного cursor."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(uuid4()),
            tenant_id="125",
            user_id="408",
            after_seq=-1,
        ),
        timeout=2,
    )

    try:
        with pytest.raises(grpc.aio.AioRpcError) as exc:
            await call.read()

        assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    finally:
        call.cancel()
