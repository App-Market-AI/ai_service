from __future__ import annotations

import asyncio
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
)
from contextlib import aclosing
from typing import Any, Never, cast
from uuid import UUID

import grpc
from src.observability import (
    get_log_context,
    get_logger,
)
from src.presentation.grpc.mappers.error_mapping import map_error

logger = get_logger(__name__)


AI_SERVICE_PREFIX = "/ai.v1.AIService/"

AI_EXECUTION_SERVICE_PREFIX = "/ai.v1.AIExecutionService/"

PROTECTED_SERVICE_PREFIXES = (
    AI_SERVICE_PREFIX,
    AI_EXECUTION_SERVICE_PREFIX,
)


type Handler = grpc.RpcMethodHandler[Any, Any]


type Continuation = Callable[
    [grpc.HandlerCallDetails],
    Awaitable[Handler | None],
]


type UnaryHandler = Callable[
    [Any, grpc.aio.ServicerContext[Any, Any]],
    Awaitable[Any],
]


type StreamHandler = Callable[
    [Any, grpc.aio.ServicerContext[Any, Any]],
    AsyncGenerator[Any, None],  # noqa: UP043
]


def _get_safe_correlation_id() -> str | None:
    """Возвращает безопасный correlation ID текущего RPC."""
    value = get_log_context().get("correlation_id")

    if not isinstance(value, str):
        return None

    if len(value) != 36:
        return None

    try:
        return str(UUID(value))

    except ValueError:
        return None


class ErrorMappingInterceptor(grpc.aio.ServerInterceptor):
    """Централизованно обрабатывает ошибки AI Service RPC."""

    @staticmethod
    async def _abort(
        *,
        error: Exception,
        context: grpc.aio.ServicerContext[Any, Any],
        rpc_method: str,
    ) -> Never:
        """Завершает RPC безопасной публичной ошибкой."""
        mapped_error = map_error(error)

        metadata = list(mapped_error.trailing_metadata())

        correlation_id = _get_safe_correlation_id()

        if correlation_id is not None:
            metadata.append(
                (
                    "x-correlation-id",
                    correlation_id,
                )
            )

        log_data = {
            "rpc_method": rpc_method,
            "grpc_status": mapped_error.status_code.name,
            "error_code": mapped_error.error_code.value,
            "error_type": type(error).__name__,
            "success": False,
        }

        # Не раскрываем исходные сообщения исключений,
        # SQL-запросы, credentials и пользовательские данные.
        if mapped_error.status_code == grpc.StatusCode.INTERNAL:
            logger.error(
                "grpc_internal_error",
                **log_data,
            )

        else:
            logger.warning(
                "grpc_application_error",
                **log_data,
            )

        await context.abort(
            mapped_error.status_code,
            mapped_error.message,
            trailing_metadata=tuple(metadata),
        )

        raise RuntimeError("gRPC context.abort returned unexpectedly")

    async def intercept_service(
        self,
        continuation: Continuation,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Handler | None:
        """Оборачивает прикладные Unary и Streaming RPC."""
        handler = await continuation(handler_call_details)

        if handler is None:
            return None

        rpc_method = handler_call_details.method

        # Не вмешиваемся в работу инфраструктурных RPC.
        if not rpc_method.startswith(PROTECTED_SERVICE_PREFIXES):
            return handler

        # Unary-Unary RPC.
        if (
            not handler.request_streaming
            and not handler.response_streaming
            and handler.unary_unary is not None
        ):
            original_unary_handler = cast(
                UnaryHandler,
                handler.unary_unary,
            )

            async def unary_unary(
                request: Any,
                context: grpc.aio.ServicerContext[Any, Any],
            ) -> Any:
                try:
                    return await original_unary_handler(
                        request,
                        context,
                    )

                except asyncio.CancelledError:
                    raise

                except grpc.aio.AbortError:
                    raise

                except Exception as exc:  # noqa: BLE001
                    await self._abort(
                        error=exc,
                        context=context,
                        rpc_method=rpc_method,
                    )

            return grpc.unary_unary_rpc_method_handler(
                unary_unary,
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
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
                try:
                    responses = original_stream_handler(
                        request,
                        context,
                    )

                    # Гарантируем закрытие асинхронного генератора.
                    async with aclosing(responses):
                        async for response in responses:
                            yield response

                except asyncio.CancelledError:
                    raise

                except grpc.aio.AbortError:
                    raise

                except Exception as exc:  # noqa: BLE001
                    await self._abort(
                        error=exc,
                        context=context,
                        rpc_method=rpc_method,
                    )

            return grpc.unary_stream_rpc_method_handler(
                unary_stream,
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            )

        return handler
