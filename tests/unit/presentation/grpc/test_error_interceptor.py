import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import grpc
import pytest

from src.domain.research.errors import (
    ResourceExhaustedError,
)
from src.observability import logging_context
from src.presentation.grpc.interceptors.errors import (
    ErrorMappingInterceptor,
)


@pytest.mark.asyncio
async def test_missing_handler():
    """Проверяет отсутствие зарегистрированного RPC."""
    interceptor = ErrorMappingInterceptor()

    continuation = AsyncMock(
        return_value=None,
    )

    details = SimpleNamespace(
        method="/ai.v1.AIService/Unknown",
        invocation_metadata=(),
    )

    result = await interceptor.intercept_service(
        continuation,
        details,
    )

    assert result is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method_name",
    [
        "/grpc.health.v1.Health/Check",
        "/grpc.health.v1.Health/Watch",
        "/grpc.reflection.v1alpha.ServerReflection/ServerReflectionInfo",
    ],
)
async def test_infrastructure_rpc_is_not_wrapped(
    method_name,
):
    """Проверяет исключение Health и Reflection."""
    interceptor = ErrorMappingInterceptor()

    handler = object()

    continuation = AsyncMock(
        return_value=handler,
    )

    details = SimpleNamespace(
        method=method_name,
        invocation_metadata=(),
    )

    result = await interceptor.intercept_service(
        continuation,
        details,
    )

    assert result is handler


@pytest.mark.asyncio
async def test_cancelled_error_propagates():
    """Проверяет сохранение семантики отмены RPC."""

    async def handler(request, context):
        raise asyncio.CancelledError()

    original = grpc.unary_unary_rpc_method_handler(
        handler,
    )

    interceptor = ErrorMappingInterceptor()

    wrapped = await interceptor.intercept_service(
        AsyncMock(return_value=original),
        SimpleNamespace(
            method="/ai.v1.AIService/GetRun",
            invocation_metadata=(),
        ),
    )

    assert wrapped is not None
    assert wrapped.unary_unary is not None

    context = AsyncMock()

    with pytest.raises(asyncio.CancelledError):
        await wrapped.unary_unary(
            object(),
            context,
        )

    context.abort.assert_not_awaited()


@pytest.mark.asyncio
async def test_existing_abort_error_propagates():
    """Проверяет сохранение ранее сформированной gRPC ошибки."""

    async def handler(request, context):
        raise grpc.aio.AbortError()

    original = grpc.unary_unary_rpc_method_handler(
        handler,
    )

    interceptor = ErrorMappingInterceptor()

    wrapped = await interceptor.intercept_service(
        AsyncMock(return_value=original),
        SimpleNamespace(
            method="/ai.v1.AIService/GetRun",
            invocation_metadata=(),
        ),
    )

    assert wrapped is not None
    assert wrapped.unary_unary is not None

    context = AsyncMock()

    with pytest.raises(grpc.aio.AbortError):
        await wrapped.unary_unary(
            object(),
            context,
        )

    context.abort.assert_not_awaited()


@pytest.mark.asyncio
async def test_abort_with_retry_metadata():
    """Проверяет формирование безопасных metadata."""
    interceptor = ErrorMappingInterceptor()

    context = AsyncMock()

    context.abort.side_effect = grpc.aio.AbortError()

    correlation_id = str(uuid4())

    with (
        logging_context(
            correlation_id=correlation_id,
        ),
        pytest.raises(grpc.aio.AbortError),
    ):
        await interceptor._abort(
            error=ResourceExhaustedError(
                "private internal information",
                retry_after_seconds=5,
            ),
            context=context,
            rpc_method="/ai.v1.AIService/StartResearch",
        )

    context.abort.assert_awaited_once()

    args = context.abort.call_args.args

    kwargs = context.abort.call_args.kwargs

    assert args[0] == grpc.StatusCode.RESOURCE_EXHAUSTED

    assert args[1] == "Service capacity exhausted"

    assert dict(kwargs["trailing_metadata"]) == {
        "x-error-code": "resource_exhausted",
        "retry-after": "5",
        "x-correlation-id": correlation_id,
    }


@pytest.mark.asyncio
async def test_stream_cancellation_closes_generator():
    """Проверяет закрытие генератора при отмене стрима."""
    started = asyncio.Event()

    closed = asyncio.Event()

    async def handler(request, context):
        try:
            started.set()

            yield b"event"

            await asyncio.sleep(60)

        finally:
            closed.set()

    original = grpc.unary_stream_rpc_method_handler(
        handler,
    )

    interceptor = ErrorMappingInterceptor()

    wrapped = await interceptor.intercept_service(
        AsyncMock(return_value=original),
        SimpleNamespace(
            method="/ai.v1.AIService/WatchRun",
            invocation_metadata=(),
        ),
    )

    assert wrapped is not None
    assert wrapped.unary_stream is not None

    context = AsyncMock()

    async def consume():
        async for _ in wrapped.unary_stream(
            b"request",
            context,
        ):
            pass

    task = asyncio.create_task(consume())

    await asyncio.wait_for(
        started.wait(),
        timeout=1,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert closed.is_set()

    context.abort.assert_not_awaited()
