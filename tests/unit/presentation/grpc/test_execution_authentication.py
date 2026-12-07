from unittest.mock import Mock
from uuid import uuid4

import pytest
from ai.v1 import ai_execution_pb2

from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity
from src.presentation.grpc.interceptors.execution_context import (
    ExecutionContextInterceptor,
)

CLAIM_METHOD = "/ai.v1.AIExecutionService/ClaimResearch"


HEARTBEAT_METHOD = "/ai.v1.AIExecutionService/HeartbeatBatch"


@pytest.fixture
def claim_request():
    """Создаёт тестовый запрос назначения исследований."""
    return ai_execution_pb2.ClaimResearchRequest(
        worker_id="worker-test",
        claim_request_id=str(uuid4()),
        max_n=5,
        wait_ms=0,
    )


@pytest.fixture
def worker_security_context():
    """Создаёт подтверждённую identity Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-test",
        ),
        worker_id="worker-test",
    )


@pytest.fixture
def grpc_context():
    """Формирует metadata сервисной аутентификации."""
    context = Mock()

    context.invocation_metadata.return_value = (
        (
            "authorization",
            "Bearer test-token",
        ),
    )

    return context


@pytest.fixture
def validator(worker_security_context):
    """Создаёт тестовый валидатор доверенного контекста."""
    validator = Mock()

    validator.authenticate.return_value.context = worker_security_context

    return validator


def test_execution_requires_authentication(
    claim_request,
    grpc_context,
):
    """Запрещает Worker RPC без настроенного валидатора."""
    interceptor = ExecutionContextInterceptor(
        token_validator=None,
    )

    with pytest.raises(UnauthenticatedError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=CLAIM_METHOD,
            context=grpc_context,
        )


def test_execution_authenticates_worker(
    validator,
    claim_request,
    grpc_context,
    worker_security_context,
):
    """Формирует доверенный Execution Context."""
    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    result = interceptor._validate_request(
        request=claim_request,
        rpc_method=CLAIM_METHOD,
        context=grpc_context,
    )

    assert result.worker_id == "worker-test"

    assert result.rpc_method == CLAIM_METHOD

    assert result.security_context is worker_security_context

    validator.authenticate.assert_called_once_with(
        "test-token",
    )


def test_execution_rejects_missing_token(
    validator,
    claim_request,
    grpc_context,
):
    """Запрещает запрос без Bearer credentials."""
    grpc_context.invocation_metadata.return_value = ()

    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    with pytest.raises(UnauthenticatedError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=CLAIM_METHOD,
            context=grpc_context,
        )

    validator.authenticate.assert_not_called()


def test_execution_rejects_duplicate_tokens(
    validator,
    claim_request,
    grpc_context,
):
    """Запрещает неоднозначную авторизацию запроса."""
    grpc_context.invocation_metadata.return_value = (
        ("authorization", "Bearer token-one"),
        ("authorization", "Bearer token-two"),
    )

    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    with pytest.raises(UnauthenticatedError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=CLAIM_METHOD,
            context=grpc_context,
        )


def test_execution_rejects_invalid_credentials(
    validator,
    claim_request,
    grpc_context,
):
    """Отклоняет credentials, не прошедшие проверку."""
    validator.authenticate.side_effect = UnauthenticatedError(
        "Invalid service credentials",
    )

    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    with pytest.raises(UnauthenticatedError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=CLAIM_METHOD,
            context=grpc_context,
        )


def test_execution_rejects_foreign_worker(
    validator,
    claim_request,
    grpc_context,
):
    """Запрещает использование чужой Worker Identity."""
    claim_request.worker_id = "worker-foreign"

    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    with pytest.raises(SecurityIdentityMismatchError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=CLAIM_METHOD,
            context=grpc_context,
        )


def test_backend_cannot_claim_research(
    validator,
    claim_request,
    grpc_context,
):
    """Запрещает Backend выполнять операции Worker."""
    validator.authenticate.return_value.context = SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-test",
        ),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=100,
        ),
    )

    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    with pytest.raises(SecurityPermissionDeniedError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=CLAIM_METHOD,
            context=grpc_context,
        )


def test_execution_rejects_unknown_method(
    validator,
    claim_request,
    grpc_context,
):
    """Запрещает RPC без явно заданного разрешения."""
    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    with pytest.raises(SecurityPermissionDeniedError):
        interceptor._validate_request(
            request=claim_request,
            rpc_method=("/ai.v1.AIExecutionService/UnknownMethod"),
            context=grpc_context,
        )


def test_execution_authenticates_heartbeat(
    validator,
    grpc_context,
):
    """Проверяет разрешение пакетного продления Lease."""
    request = ai_execution_pb2.HeartbeatBatchRequest(
        worker_id="worker-test",
    )

    interceptor = ExecutionContextInterceptor(
        token_validator=validator,
    )

    result = interceptor._validate_request(
        request=request,
        rpc_method=HEARTBEAT_METHOD,
        context=grpc_context,
    )

    assert result.worker_id == "worker-test"

    assert result.rpc_method == HEARTBEAT_METHOD
