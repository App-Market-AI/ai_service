import asyncio
from uuid import uuid4

import grpc
import pytest
import pytest_asyncio

from src.observability import get_log_context
from src.presentation.grpc.interceptors import (
    LoggingInterceptor,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


async def unary_handler(request, context):
    """Возвращает correlation ID текущего RPC."""
    await asyncio.sleep(0)

    correlation_id = get_log_context()["correlation_id"]

    return correlation_id.encode()


async def stream_handler(request, context):
    """Возвращает correlation ID в нескольких streaming messages."""
    for _ in range(3):
        await asyncio.sleep(0)

        correlation_id = get_log_context()["correlation_id"]

        yield correlation_id.encode()


async def abort_handler(request, context):
    """Имитирует прикладную ошибку gRPC."""
    await context.abort(
        grpc.StatusCode.INVALID_ARGUMENT,
        "Invalid test request",
    )


@pytest_asyncio.fixture
async def channel():
    """Запускает тестовый gRPC Server с настоящим interceptor."""
    server = grpc.aio.server(
        interceptors=(LoggingInterceptor(),),
    )

    handler = grpc.method_handlers_generic_handler(
        "test.Interceptor",
        {
            "Unary": grpc.unary_unary_rpc_method_handler(
                unary_handler,
            ),
            "Stream": grpc.unary_stream_rpc_method_handler(
                stream_handler,
            ),
            "Abort": grpc.unary_unary_rpc_method_handler(
                abort_handler,
            ),
        },
    )

    server.add_generic_rpc_handlers(
        (handler,),
    )

    port = server.add_insecure_port(
        "127.0.0.1:0",
    )

    await server.start()

    try:
        async with grpc.aio.insecure_channel(
            f"127.0.0.1:{port}",
        ) as channel:
            yield channel

    finally:
        await server.stop(grace=0)


async def test_unary_context(channel):
    """Проверяет correlation context обычного RPC."""
    correlation_id = str(uuid4())

    rpc = channel.unary_unary(
        "/test.Interceptor/Unary",
    )

    response = await rpc(
        b"",
        metadata=(("x-correlation-id", correlation_id),),
        timeout=1,
    )

    assert response.decode() == correlation_id


async def test_stream_context(channel):
    """Проверяет сохранение контекста на протяжении стрима."""
    correlation_id = str(uuid4())

    rpc = channel.unary_stream(
        "/test.Interceptor/Stream",
    )

    call = rpc(
        b"",
        metadata=(("x-correlation-id", correlation_id),),
        timeout=2,
    )

    responses = [response.decode() async for response in call]

    assert responses == [
        correlation_id,
        correlation_id,
        correlation_id,
    ]


async def test_concurrent_rpc_context_isolation(channel):
    """Проверяет изоляцию контекстов конкурентных RPC."""
    rpc = channel.unary_unary(
        "/test.Interceptor/Unary",
    )

    correlation_ids = [str(uuid4()) for _ in range(20)]

    async def execute(correlation_id):
        response = await rpc(
            b"",
            metadata=(("x-correlation-id", correlation_id),),
            timeout=2,
        )

        return response.decode()

    results = await asyncio.gather(
        *(execute(correlation_id) for correlation_id in correlation_ids)
    )

    assert results == correlation_ids


async def test_abort_status_preserved(channel):
    """Проверяет сохранение исходного gRPC error status."""
    rpc = channel.unary_unary(
        "/test.Interceptor/Abort",
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await rpc(
            b"",
            timeout=1,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT
