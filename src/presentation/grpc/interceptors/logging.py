from __future__ import annotations

import asyncio
import time
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
)
from contextlib import aclosing, asynccontextmanager
from typing import Any, cast
from uuid import UUID

import grpc
from src.observability import (
    generate_correlation_id,
    get_logger,
    logging_context,
)

logger = get_logger(__name__)


HEALTH_SERVICE_PREFIX = "/grpc.health.v1.Health/"

REFLECTION_SERVICE_PREFIX = "/grpc.reflection."


# Тип зарегистрированного gRPC-обработчика.
type Handler = grpc.RpcMethodHandler[Any, Any]


# Функция получения следующего обработчика.
type Continuation = Callable[
    [grpc.HandlerCallDetails],
    Awaitable[Handler | None],
]


# Асинхронный Unary-Unary обработчик.
type UnaryHandler = Callable[
    [Any, grpc.aio.ServicerContext[Any, Any]],
    Awaitable[Any],
]


# Асинхронный Unary-Stream обработчик.
type StreamHandler = Callable[
    [Any, grpc.aio.ServicerContext[Any, Any]],
    AsyncGenerator[Any, None],  # noqa: UP043
]


def extract_correlation_id(
    metadata: Any,
) -> str:
    """Получает корректный correlation ID или создаёт новый."""
    values = [
        value for key, value in metadata or () if key.lower() == "x-correlation-id"
    ]

    if len(values) != 1:
        return generate_correlation_id()

    value = values[0]

    if not isinstance(value, str) or len(value) > 36:
        return generate_correlation_id()

    try:
        return str(UUID(value))

    except ValueError:
        return generate_correlation_id()


class LoggingInterceptor(grpc.aio.ServerInterceptor):
    """Логирует асинхронные входящие gRPC-вызовы."""

    def __init__(
        self,
        *,
        log_health_requests: bool = False,
    ) -> None:
        self._log_health_requests = log_health_requests

    @asynccontextmanager
    async def _call_scope(
        self,
        *,
        method: str,
        correlation_id: str,
        context: grpc.aio.ServicerContext[Any, Any],
    ) -> AsyncIterator[None]:
        """Устанавливает контекст и регистрирует результат RPC."""
        started_at = time.perf_counter()

        status = grpc.StatusCode.OK

        error_type: str | None = None

        with logging_context(
            correlation_id=correlation_id,
        ):
            logger.info(
                "grpc_request_started",
                rpc_method=method,
            )

            try:
                yield

            except asyncio.CancelledError:
                status = grpc.StatusCode.CANCELLED

                error_type = "CancelledError"

                raise

            except grpc.aio.AbortError as exc:
                status = context.code() or grpc.StatusCode.UNKNOWN

                error_type = type(exc).__name__

                raise

            except Exception as exc:
                status = context.code() or grpc.StatusCode.UNKNOWN

                error_type = type(exc).__name__

                raise

            finally:
                elapsed_ms = (time.perf_counter() - started_at) * 1000

                context_status = context.code()

                if context_status is not None:
                    status = context_status

                if status == grpc.StatusCode.OK:
                    logger.info(
                        "grpc_request_completed",
                        rpc_method=method,
                        grpc_status=status.name,
                        duration_ms=round(elapsed_ms, 3),
                        success=True,
                    )

                else:
                    logger.warning(
                        "grpc_request_failed",
                        rpc_method=method,
                        grpc_status=status.name,
                        duration_ms=round(elapsed_ms, 3),
                        error_type=error_type,
                        success=False,
                    )

    async def intercept_service(
        self,
        continuation: Continuation,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Handler | None:
        """Оборачивает поддерживаемые типы RPC-обработчиков."""
        handler = await continuation(handler_call_details)

        if handler is None:
            return None

        method = handler_call_details.method

        if not self._log_health_requests and method.startswith(HEALTH_SERVICE_PREFIX):
            return handler

        if method.startswith(REFLECTION_SERVICE_PREFIX):
            return handler

        correlation_id = extract_correlation_id(
            handler_call_details.invocation_metadata,
        )

        # Unary-Unary RPC.
        if (
            not handler.request_streaming
            and not handler.response_streaming
            and handler.unary_unary is not None
        ):
            original_handler = cast(
                UnaryHandler,
                handler.unary_unary,
            )

            async def unary_unary(
                request: Any,
                context: grpc.aio.ServicerContext[Any, Any],
            ) -> Any:
                async with self._call_scope(
                    method=method,
                    correlation_id=correlation_id,
                    context=context,
                ):
                    return await original_handler(
                        request,
                        context,
                    )

            return grpc.unary_unary_rpc_method_handler(
                unary_unary,
                request_deserializer=(handler.request_deserializer),
                response_serializer=(handler.response_serializer),
            )

        # Unary-Stream RPC.
        if (
            not handler.request_streaming
            and handler.response_streaming
            and handler.unary_stream is not None
        ):
            original_stream_handler = cast(
                StreamHandler,
                handler.unary_stream,
            )

            async def unary_stream(
                request: Any,
                context: grpc.aio.ServicerContext[Any, Any],
            ) -> AsyncIterator[Any]:
                async with self._call_scope(
                    method=method,
                    correlation_id=correlation_id,
                    context=context,
                ):
                    responses = original_stream_handler(
                        request,
                        context,
                    )

                    async with aclosing(responses):
                        async for response in responses:
                            yield response

            return grpc.unary_stream_rpc_method_handler(
                unary_stream,
                request_deserializer=(handler.request_deserializer),
                response_serializer=(handler.response_serializer),
            )

        return handler
