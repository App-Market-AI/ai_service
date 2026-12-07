from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final, cast

from ai.v1 import ai_execution_pb2

import grpc
from src.domain.research.errors import InvalidArgumentError
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.errors import (
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.policy import SecurityPolicy
from src.observability import logging_context
from src.presentation.grpc.interceptors.context import (
    Continuation,
    Handler,
    UnaryHandler,
    extract_service_token,
)
from src.security.service_token import ServiceTokenValidator

AI_EXECUTION_SERVICE_PREFIX: Final[str] = "/ai.v1.AIExecutionService/"


EXECUTION_RPC_PERMISSIONS: Final[dict[str, SecurityPermission]] = {
    "/ai.v1.AIExecutionService/ClaimResearch": (SecurityPermission.CLAIM_RESEARCH),
    "/ai.v1.AIExecutionService/HeartbeatBatch": (SecurityPermission.HEARTBEAT),
    "/ai.v1.AIExecutionService/CompleteResearch": (
        SecurityPermission.FINALIZE_RESEARCH
    ),
    "/ai.v1.AIExecutionService/FailResearch": (SecurityPermission.FINALIZE_RESEARCH),
}


@dataclass(frozen=True, slots=True)
class ExecutionRequestContext:
    """Содержит доверенный контекст выполнения Worker RPC."""

    worker_id: str

    rpc_method: str

    security_context: SecurityContext


_execution_request_context: ContextVar[ExecutionRequestContext | None] = ContextVar(
    "grpc_execution_request_context",
    default=None,
)


def get_execution_request_context() -> ExecutionRequestContext:
    """Возвращает доверенный контекст текущего Execution RPC."""
    context = _execution_request_context.get()

    if context is None:
        raise UnauthenticatedError(
            "Execution authentication is required",
        )

    return context


@contextmanager
def bind_execution_request_context(
    context: ExecutionRequestContext,
) -> Iterator[None]:
    """Устанавливает контекст на время выполнения Worker RPC."""
    token = _execution_request_context.set(
        context,
    )

    try:
        with logging_context(
            worker_id=context.worker_id,
        ):
            yield

    finally:
        _execution_request_context.reset(
            token,
        )


class ExecutionContextInterceptor(
    grpc.aio.ServerInterceptor,
):
    """Аутентифицирует внутренние RPC исполнительного сервиса."""

    def __init__(
        self,
        *,
        token_validator: ServiceTokenValidator | None,
    ) -> None:
        self._token_validator = token_validator

    @staticmethod
    def _extract_worker_id(
        request: Any,
    ) -> str:
        """Получает Worker ID из поддерживаемого Execution RPC."""
        if isinstance(
            request,
            (
                ai_execution_pb2.ClaimResearchRequest,
                ai_execution_pb2.HeartbeatBatchRequest,
            ),
        ):
            return request.worker_id

        if isinstance(
            request,
            (
                ai_execution_pb2.CompleteResearchRequest,
                ai_execution_pb2.FailResearchRequest,
            ),
        ):
            if not request.HasField("context"):
                raise InvalidArgumentError(
                    "Finalization context is required",
                )

            return request.context.worker_id

        raise SecurityPermissionDeniedError(
            "Unsupported execution request",
        )

    def _validate_request(
        self,
        *,
        request: Any,
        rpc_method: str,
        context: grpc.aio.ServicerContext[Any, Any],
    ) -> ExecutionRequestContext:
        """Проверяет credentials, разрешения и identity Worker."""
        validator = self._token_validator

        if validator is None:
            raise UnauthenticatedError(
                "Execution authentication is required",
            )

        token = extract_service_token(
            context.invocation_metadata(),
        )

        authenticated = validator.authenticate(
            token,
        )

        security_context = authenticated.context

        permission = EXECUTION_RPC_PERMISSIONS.get(
            rpc_method,
        )

        if permission is None:
            raise SecurityPermissionDeniedError(
                "Execution operation is not permitted",
            )

        SecurityPolicy.ensure_permission(
            security_context,
            permission,
        )

        requested_worker_id = self._extract_worker_id(
            request,
        )

        worker_id = SecurityPolicy.ensure_worker_identity(
            security_context,
            requested_worker_id,
        )

        return ExecutionRequestContext(
            worker_id=worker_id,
            rpc_method=rpc_method,
            security_context=security_context,
        )

    async def intercept_service(
        self,
        continuation: Continuation,
        handler_call_details: grpc.HandlerCallDetails,
    ) -> Handler | None:
        """Защищает зарегистрированные Execution RPC."""
        handler = await continuation(
            handler_call_details,
        )

        if handler is None:
            return None

        method = handler_call_details.method

        if not method.startswith(
            AI_EXECUTION_SERVICE_PREFIX,
        ):
            return handler

        if (
            handler.request_streaming
            or handler.response_streaming
            or handler.unary_unary is None
        ):
            # Не возвращаем неподдерживаемый handler
            # без проверки безопасности.
            return None

        original_handler = cast(
            UnaryHandler,
            handler.unary_unary,
        )

        async def unary_unary(
            request: Any,
            context: grpc.aio.ServicerContext[Any, Any],
        ) -> Any:
            """Выполняет RPC в доверенном контексте Worker."""
            execution_context = self._validate_request(
                request=request,
                rpc_method=method,
                context=context,
            )

            with bind_execution_request_context(
                execution_context,
            ):
                return await original_handler(
                    request,
                    context,
                )

        return grpc.unary_unary_rpc_method_handler(
            unary_unary,
            request_deserializer=handler.request_deserializer,
            response_serializer=handler.response_serializer,
        )
