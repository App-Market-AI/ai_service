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
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.errors import (
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.policy import SecurityPolicy
from src.observability import (
    get_logger,
    logging_context,
)
from src.security.service_token import (
    ServiceTokenValidator,
)

logger = get_logger(__name__)


AI_SERVICE_PREFIX: Final[str] = "/ai.v1.AIService/"

RPC_PERMISSIONS: Final[dict[str, SecurityPermission]] = {
    "/ai.v1.AIService/StartResearch": (SecurityPermission.START_RESEARCH),
    "/ai.v1.AIService/GetRun": (SecurityPermission.GET_RESEARCH),
    "/ai.v1.AIService/CancelRun": (SecurityPermission.CANCEL_RESEARCH),
    "/ai.v1.AIService/WatchRun": (SecurityPermission.WATCH_RESEARCH),
}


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

    security_context: SecurityContext | None = None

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


def extract_service_token(
    metadata: Any,
) -> str:
    """Извлекает единственный Bearer Token из metadata."""
    values = [value for key, value in metadata or () if key.lower() == "authorization"]

    if len(values) != 1:
        raise UnauthenticatedError("Service credentials are required")

    value = values[0]

    if not isinstance(value, str):
        raise UnauthenticatedError("Invalid service credentials")

    scheme, separator, token = value.partition(" ")

    if (
        separator != " "
        or scheme.lower() != "bearer"
        or not token
        or any(character.isspace() for character in token)
    ):
        raise UnauthenticatedError("Invalid service credentials")

    return token


class RequestContextInterceptor(
    grpc.aio.ServerInterceptor,
):
    """Проверяет identity и формирует контекст AI Service RPC."""

    def __init__(
        self,
        *,
        token_validator: ServiceTokenValidator | None = None,
    ) -> None:
        self._token_validator = token_validator

    async def _validate_request(
        self,
        request: Any,
        rpc_method: str,
        context: grpc.aio.ServicerContext[Any, Any],
    ) -> RequestContext:
        """Аутентифицирует сервис и проверяет identity запроса."""
        validator = self._token_validator

        # Режим совместимости существующих dev/test проверок.
        if validator is None:
            return build_request_context(
                request=request,
                rpc_method=rpc_method,
            )

        token = extract_service_token(context.invocation_metadata())

        authenticated = validator.authenticate(token)

        security_context = authenticated.context

        permission = RPC_PERMISSIONS.get(rpc_method)

        if permission is None:
            raise SecurityPermissionDeniedError("Operation is not permitted")

        SecurityPolicy.ensure_permission(
            security_context,
            permission,
        )

        request_context = build_request_context(
            request=request,
            rpc_method=rpc_method,
        )

        trusted_identity = SecurityPolicy.ensure_research_identity(
            security_context,
            request_context.identity,
        )

        return RequestContext(
            identity=trusted_identity,
            rpc_method=request_context.rpc_method,
            request_id=request_context.request_id,
            run_id=request_context.run_id,
            security_context=security_context,
        )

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
