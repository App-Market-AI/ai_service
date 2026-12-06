import pytest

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
from src.domain.security.policy import SecurityPolicy


@pytest.fixture
def backend_context():
    """Создаёт доверенный Backend Context."""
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
def worker_context():
    """Создаёт доверенный Worker Context."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="ai-worker-service",
        ),
        worker_id="worker-01",
    )


@pytest.mark.parametrize(
    "permission",
    [
        SecurityPermission.START_RESEARCH,
        SecurityPermission.GET_RESEARCH,
        SecurityPermission.CANCEL_RESEARCH,
        SecurityPermission.WATCH_RESEARCH,
    ],
)
def test_backend_permissions(
    backend_context,
    permission,
):
    """Разрешает Backend выполнять пользовательские операции."""
    SecurityPolicy.ensure_permission(
        backend_context,
        permission,
    )


@pytest.mark.parametrize(
    "permission",
    [
        SecurityPermission.CLAIM_RESEARCH,
        SecurityPermission.HEARTBEAT,
        SecurityPermission.READ_EXECUTION_CONTEXT,
        SecurityPermission.WRITE_EXECUTION_ARTIFACTS,
        SecurityPermission.CONSUME_TOOL_BUDGET,
        SecurityPermission.MANAGE_LLM_BUDGET,
        SecurityPermission.COMPLETE_STEP,
        SecurityPermission.FINALIZE_RESEARCH,
    ],
)
def test_backend_cannot_execute_worker_operations(
    backend_context,
    permission,
):
    """Запрещает Backend исполнительные операции."""
    with pytest.raises(SecurityPermissionDeniedError):
        SecurityPolicy.ensure_permission(
            backend_context,
            permission,
        )


@pytest.mark.parametrize(
    "permission",
    [
        SecurityPermission.CLAIM_RESEARCH,
        SecurityPermission.HEARTBEAT,
        SecurityPermission.READ_EXECUTION_CONTEXT,
        SecurityPermission.WRITE_EXECUTION_ARTIFACTS,
        SecurityPermission.CONSUME_TOOL_BUDGET,
        SecurityPermission.MANAGE_LLM_BUDGET,
        SecurityPermission.COMPLETE_STEP,
        SecurityPermission.FINALIZE_RESEARCH,
    ],
)
def test_worker_permissions(
    worker_context,
    permission,
):
    """Разрешает Worker исполнительные операции."""
    SecurityPolicy.ensure_permission(
        worker_context,
        permission,
    )


@pytest.mark.parametrize(
    "permission",
    [
        SecurityPermission.START_RESEARCH,
        SecurityPermission.GET_RESEARCH,
        SecurityPermission.CANCEL_RESEARCH,
        SecurityPermission.WATCH_RESEARCH,
    ],
)
def test_worker_cannot_execute_backend_operations(
    worker_context,
    permission,
):
    """Запрещает Worker пользовательские операции."""
    with pytest.raises(SecurityPermissionDeniedError):
        SecurityPolicy.ensure_permission(
            worker_context,
            permission,
        )


@pytest.mark.parametrize(
    "permission",
    list(SecurityPermission),
)
def test_missing_context_is_rejected(permission):
    """Запрещает любую операцию без аутентификации."""
    with pytest.raises(UnauthenticatedError):
        SecurityPolicy.ensure_permission(
            None,
            permission,
        )


def test_matching_research_identity(backend_context):
    """Разрешает использование подтверждённой identity."""
    identity = ResearchIdentity(
        tenant_id=125,
        user_id=408,
    )

    result = SecurityPolicy.ensure_research_identity(
        backend_context,
        identity,
    )

    assert result == identity


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (126, 408),
        (125, 409),
        (126, 409),
    ],
)
def test_research_identity_mismatch(
    backend_context,
    tenant_id,
    user_id,
):
    """Отклоняет подмену tenant или user."""
    with pytest.raises(SecurityIdentityMismatchError):
        SecurityPolicy.ensure_research_identity(
            backend_context,
            ResearchIdentity(
                tenant_id=tenant_id,
                user_id=user_id,
            ),
        )


def test_worker_cannot_request_user_identity(worker_context):
    """Запрещает Worker получить пользовательскую identity."""
    with pytest.raises(SecurityPermissionDeniedError):
        SecurityPolicy.require_research_identity(
            worker_context,
        )


def test_backend_cannot_request_worker_identity(
    backend_context,
):
    """Запрещает Backend получить Worker ID."""
    with pytest.raises(SecurityPermissionDeniedError):
        SecurityPolicy.require_worker_identity(
            backend_context,
        )


def test_matching_worker_identity(worker_context):
    """Подтверждает корректный Worker ID."""
    result = SecurityPolicy.ensure_worker_identity(
        worker_context,
        "worker-01",
    )

    assert result == "worker-01"


def test_worker_identity_mismatch(worker_context):
    """Отклоняет подмену Worker ID."""
    with pytest.raises(SecurityIdentityMismatchError):
        SecurityPolicy.ensure_worker_identity(
            worker_context,
            "worker-02",
        )


def test_unknown_permission_is_rejected(backend_context):
    """Отклоняет неизвестное разрешение."""
    with pytest.raises(SecurityPermissionDeniedError):
        SecurityPolicy.ensure_permission(
            backend_context,
            "unknown.permission",
        )
