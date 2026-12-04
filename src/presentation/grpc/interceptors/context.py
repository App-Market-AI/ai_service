from __future__ import annotations

from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Awaitable,
    Callable,
    Iterator,
)
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final, cast
from uuid import UUID

from ai.v1 import ai_service_pb2

import grpc
from src.domain.research.identity import (
    InvalidIdentityError,
    ResearchIdentity,
    parse_identity_uuid,
)
from src.observability import (
    get_logger,
    logging_context,
)

logger = get_logger(__name__)


AI_SERVICE_PREFIX: Final[str] = "/ai.v1.AIService/"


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


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Содержит проверенный контекст входящего RPC."""

    identity: ResearchIdentity

    rpc_method: str

    request_id: UUID | None = None

    run_id: UUID | None = None

    @property
    def tenant_id(self) -> int:
        """Возвращает идентификатор tenant."""
        return self.identity.tenant_id

    @property
    def user_id(self) -> int:
        """Возвращает идентификатор пользователя."""
        return self.identity.user_id


_request_context: ContextVar[RequestContext | None] = ContextVar(
    "grpc_request_context",
    default=None,
)


class RequestContextNotFoundError(RuntimeError):
    """Контекст входящего RPC отсутствует."""


def get_request_context() -> RequestContext:
    """Возвращает активный контекст входящего RPC."""
    context = _request_context.get()

    if context is None:
        raise RequestContextNotFoundError("Request context is not available")

    return context


@contextmanager
def bind_request_context(
    context: RequestContext,
) -> Iterator[None]:
    """Устанавливает контекст на время выполнения RPC."""
    token = _request_context.set(context)

    try:
        with logging_context(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            request_id=(
                str(context.request_id) if context.request_id is not None else None
            ),
            run_id=(str(context.run_id) if context.run_id is not None else None),
        ):
            yield

    finally:
        _request_context.reset(token)


def build_request_context(
    request: Any,
    rpc_method: str,
) -> RequestContext:
    """Формирует immutable context из protobuf-запроса."""
    if isinstance(
        request,
        ai_service_pb2.StartResearchRequest,
    ):
        return RequestContext(
            identity=ResearchIdentity.from_wire(
                tenant_id=request.tenant_id,
                user_id=request.user_id,
            ),
            rpc_method=rpc_method,
            request_id=parse_identity_uuid(
                request.request_id,
                "request_id",
            ),
        )

    if isinstance(
        request,
        (
            ai_service_pb2.GetRunRequest,
            ai_service_pb2.CancelRunRequest,
            ai_service_pb2.WatchRunRequest,
        ),
    ):
        return RequestContext(
            identity=ResearchIdentity.from_wire(
                tenant_id=request.tenant_id,
                user_id=request.user_id,
            ),
            rpc_method=rpc_method,
            run_id=parse_identity_uuid(
                request.run_id,
                "run_id",
            ),
        )

    raise InvalidIdentityError("request")


class RequestContextInterceptor(
    grpc.aio.ServerInterceptor,
):
    """Проверяет identity и формирует контекст AI Service RPC."""

    @staticmethod
    async def _validate_request(
        request: Any,
        rpc_method: str,
        context: grpc.aio.ServicerContext[Any, Any],
    ) -> RequestContext:
        """Отклоняет запросы с некорректной identity."""
        try:
            return build_request_context(
                request=request,
                rpc_method=rpc_method,
            )

        except InvalidIdentityError as exc:
            logger.warning(
                "grpc_request_identity_invalid",
                rpc_method=rpc_method,
                error_code="invalid_identity",
            )

            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                f"Invalid {exc.field_name}",
            )

            raise RuntimeError("gRPC context.abort returned unexpectedly")

    async def intercept_service(
        self,
        continuation: Continuation,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Handler | None:
        """Оборачивает входящие RPC AI Service."""
        handler = await continuation(handler_call_details)

        if handler is None:
            return None

        method = handler_call_details.method

        # Health и Reflection не требуют пользовательской identity.
        if not method.startswith(AI_SERVICE_PREFIX):
            return handler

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
                request_context = await self._validate_request(
                    request=request,
                    rpc_method=method,
                    context=context,
                )

                with bind_request_context(request_context):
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
                request_context = await self._validate_request(
                    request=request,
                    rpc_method=method,
                    context=context,
                )

                with bind_request_context(request_context):
                    responses = original_stream_handler(
                        request,
                        context,
                    )

                    # Гарантируем закрытие async generator.
                    async with aclosing(responses):
                        async for response in responses:
                            yield response

            return grpc.unary_stream_rpc_method_handler(
                unary_stream,
                request_deserializer=(handler.request_deserializer),
                response_serializer=(handler.response_serializer),
            )

        # Неподдерживаемые RPC не должны обходить
        # обязательную проверку identity.
        async def unsupported_handler(
            request: Any,
            context: grpc.aio.ServicerContext[Any, Any],
        ) -> Any:
            await context.abort(
                grpc.StatusCode.UNIMPLEMENTED,
                "Unsupported RPC type",
            )

            raise RuntimeError("gRPC context.abort returned unexpectedly")

        if handler.request_streaming:
            if handler.response_streaming:
                return grpc.stream_stream_rpc_method_handler(
                    unsupported_handler,
                    request_deserializer=(handler.request_deserializer),
                    response_serializer=(handler.response_serializer),
                )

            return grpc.stream_unary_rpc_method_handler(
                unsupported_handler,
                request_deserializer=(handler.request_deserializer),
                response_serializer=(handler.response_serializer),
            )

        return grpc.unary_unary_rpc_method_handler(
            unsupported_handler,
            request_deserializer=(handler.request_deserializer),
            response_serializer=(handler.response_serializer),
        )
