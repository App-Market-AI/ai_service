from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import grpc
import pytest
from ai.v1 import ai_execution_pb2, ai_service_pb2

from src.domain.research.errors import InvalidArgumentError
from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import (
    SecurityPermission,
    ServiceKind,
)
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity
from src.presentation.grpc.interceptors.execution_context import (
    EXECUTION_RPC_PERMISSIONS,
    ExecutionContextInterceptor,
    get_execution_request_context,
)

COMPLETE_METHOD = "/ai.v1.AIExecutionService/CompleteResearch"

FAIL_METHOD = "/ai.v1.AIExecutionService/FailResearch"


@pytest.fixture
def worker_security_context():
    """Создаёт подтверждённую identity Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-01",
        ),
        worker_id="worker-01",
    )


@pytest.fixture
def backend_security_context():
    """Создаёт подтверждённую identity Backend."""
    return SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
    )


@pytest.fixture
def token_validator(
    worker_security_context,
):
    """Создаёт Mock валидатора сервисных токенов."""
    validator = Mock()

    validator.authenticate.return_value = Mock(
        context=worker_security_context,
    )

    return validator


@pytest.fixture
def grpc_context():
    """Создаёт gRPC-контекст с сервисным токеном."""
    context = Mock()

    context.invocation_metadata.return_value = (
        ("authorization", "Bearer service-token"),
    )

    return context


@pytest.fixture
def interceptor(
    token_validator,
):
    """Создаёт interceptor защищённого Execution API."""
    return ExecutionContextInterceptor(
        token_validator=token_validator,
    )


def build_finalization_request(
    method: str,
    *,
    worker_id: str = "worker-01",
):
    """Создаёт protobuf-запрос выбранной операции финализации."""
    context = ai_execution_pb2.ResearchFinalizationContext(
        worker_id=worker_id,
        run_id=str(uuid4()),
        tenant_id="125",
        fence=1,
        finalization_request_id=str(uuid4()),
    )

    if method == COMPLETE_METHOD:
        return ai_execution_pb2.CompleteResearchRequest(
            context=context,
            result_kind=ai_service_pb2.FULL,
            result_json='{"answer":"Research completed"}',
            result_schema_version=1,
        )

    if method == FAIL_METHOD:
        return ai_execution_pb2.FailResearchRequest(
            context=context,
            error_code="internal_error",
        )

    raise ValueError(
        "Unsupported test RPC method",
    )


async def wrap_handler(
    interceptor,
    *,
    method: str,
    original_handler,
):
    """Оборачивает тестовый RPC настоящим interceptor."""
    continuation = AsyncMock(
        return_value=grpc.unary_unary_rpc_method_handler(
            original_handler,
        ),
    )

    handler_call_details = Mock(
        method=method,
    )

    handler = await interceptor.intercept_service(
        continuation,
        handler_call_details,
    )

    assert handler is not None

    assert handler.unary_unary is not None

    return handler.unary_unary


@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
def test_finalization_rpc_requires_finalize_permission(
    method,
):
    """Требует отдельное разрешение на финализацию."""
    assert EXECUTION_RPC_PERMISSIONS[method] == (SecurityPermission.FINALIZE_RESEARCH)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_authenticates_worker(
    interceptor,
    token_validator,
    worker_security_context,
    grpc_context,
    method,
):
    """Передаёт подтверждённый контекст в защищённый RPC."""
    request = build_finalization_request(
        method,
    )

    async def original_handler(
        request,
        context,
    ):
        """Проверяет доверенный контекст внутри RPC."""
        execution_context = get_execution_request_context()

        assert execution_context.worker_id == "worker-01"

        assert execution_context.rpc_method == method

        assert execution_context.security_context is (worker_security_context)

        return "authenticated"

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    response = await handler(
        request,
        grpc_context,
    )

    assert response == "authenticated"

    token_validator.authenticate.assert_called_once_with(
        "service-token",
    )

    # Контекст не должен сохраняться после завершения RPC.
    with pytest.raises(UnauthenticatedError):
        get_execution_request_context()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_rejects_missing_token(
    interceptor,
    grpc_context,
    method,
):
    """Запрещает вызов RPC без сервисного токена."""
    grpc_context.invocation_metadata.return_value = ()

    request = build_finalization_request(
        method,
    )

    original_handler = AsyncMock()

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(UnauthenticatedError):
        await handler(
            request,
            grpc_context,
        )

    original_handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_rejects_missing_validator(
    grpc_context,
    method,
):
    """Запрещает выполнение без настроенной аутентификации."""
    interceptor = ExecutionContextInterceptor(
        token_validator=None,
    )

    request = build_finalization_request(
        method,
    )

    original_handler = AsyncMock()

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(UnauthenticatedError):
        await handler(
            request,
            grpc_context,
        )

    original_handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_rejects_invalid_token(
    interceptor,
    token_validator,
    grpc_context,
    method,
):
    """Не выполняет RPC с недействительным сервисным токеном."""
    token_validator.authenticate.side_effect = UnauthenticatedError(
        "Invalid service token",
    )

    request = build_finalization_request(
        method,
    )

    original_handler = AsyncMock()

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(UnauthenticatedError):
        await handler(
            request,
            grpc_context,
        )

    original_handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_rejects_backend_service(
    interceptor,
    token_validator,
    backend_security_context,
    grpc_context,
    method,
):
    """Запрещает Backend самостоятельно завершать исследование."""
    token_validator.authenticate.return_value = Mock(
        context=backend_security_context,
    )

    request = build_finalization_request(
        method,
    )

    original_handler = AsyncMock()

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(SecurityPermissionDeniedError):
        await handler(
            request,
            grpc_context,
        )

    original_handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_rejects_foreign_worker_identity(
    interceptor,
    grpc_context,
    method,
):
    """Запрещает подмену Worker ID внутри контекста финализации."""
    request = build_finalization_request(
        method,
        worker_id="worker-02",
    )

    original_handler = AsyncMock()

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(SecurityIdentityMismatchError):
        await handler(
            request,
            grpc_context,
        )

    original_handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_rejects_missing_context(
    interceptor,
    grpc_context,
    method,
):
    """Отклоняет запрос без protobuf-контекста финализации."""
    request = build_finalization_request(
        method,
    )

    request.ClearField(
        "context",
    )

    original_handler = AsyncMock()

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(InvalidArgumentError):
        await handler(
            request,
            grpc_context,
        )

    original_handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method",
    [
        COMPLETE_METHOD,
        FAIL_METHOD,
    ],
)
async def test_finalization_clears_context_after_error(
    interceptor,
    grpc_context,
    method,
):
    """Очищает доверенный контекст после исключения в RPC."""
    request = build_finalization_request(
        method,
    )

    async def original_handler(
        request,
        context,
    ):
        """Имитирует ошибку внутри аутентифицированного RPC."""
        execution_context = get_execution_request_context()

        assert execution_context.worker_id == "worker-01"

        raise RuntimeError(
            "Execution failed",
        )

    handler = await wrap_handler(
        interceptor,
        method=method,
        original_handler=original_handler,
    )

    with pytest.raises(
        RuntimeError,
        match="Execution failed",
    ):
        await handler(
            request,
            grpc_context,
        )

    with pytest.raises(UnauthenticatedError):
        get_execution_request_context()
