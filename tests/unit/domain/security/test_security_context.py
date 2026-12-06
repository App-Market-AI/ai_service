import pytest

from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    InvalidSecurityContextError,
)
from src.domain.security.identity import ServiceIdentity


@pytest.fixture
def backend():
    """Создаёт идентичность Backend Service."""
    return ServiceIdentity(
        service_kind=ServiceKind.BACKEND,
        subject="backend-service",
    )


@pytest.fixture
def worker():
    """Создаёт идентичность Worker Service."""
    return ServiceIdentity(
        service_kind=ServiceKind.AI_WORKER,
        subject="ai-worker-service",
    )


@pytest.fixture
def research_identity():
    """Создаёт пользовательскую идентичность."""
    return ResearchIdentity(
        tenant_id=125,
        user_id=408,
    )


def test_backend_context(
    backend,
    research_identity,
):
    """Создаёт корректный Backend Context."""
    context = SecurityContext.for_backend(
        service=backend,
        identity=research_identity,
    )

    assert context.service == backend
    assert context.research_identity == research_identity
    assert context.worker_id is None


def test_worker_context(worker):
    """Создаёт корректный Worker Context."""
    context = SecurityContext.for_worker(
        service=worker,
        worker_id="worker-01",
    )

    assert context.service == worker
    assert context.research_identity is None
    assert context.worker_id == "worker-01"


def test_backend_requires_research_identity(backend):
    """Запрещает Backend Context без пользователя."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext(
            service=backend,
        )


def test_worker_requires_worker_identity(worker):
    """Запрещает Worker Context без Worker ID."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext(
            service=worker,
        )


def test_backend_cannot_impersonate_worker(
    backend,
    research_identity,
):
    """Запрещает Backend использовать Worker identity."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext(
            service=backend,
            research_identity=research_identity,
            worker_id="worker-01",
        )


def test_worker_cannot_impersonate_user(
    worker,
    research_identity,
):
    """Запрещает Worker использовать пользовательский контекст."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext(
            service=worker,
            research_identity=research_identity,
            worker_id="worker-01",
        )


def test_worker_cannot_create_backend_context(
    worker,
    research_identity,
):
    """Запрещает создание Backend Context от Worker."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext.for_backend(
            service=worker,
            identity=research_identity,
        )


def test_backend_cannot_create_worker_context(backend):
    """Запрещает создание Worker Context от Backend."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext.for_worker(
            service=backend,
            worker_id="worker-01",
        )


@pytest.mark.parametrize(
    "worker_id",
    [
        "",
        " ",
        "\t",
        " worker",
        "worker ",
        "worker\x00",
        "a" * 129,
        None,
        125,
    ],
)
def test_invalid_worker_identity(
    worker,
    worker_id,
):
    """Отклоняет некорректный Worker ID."""
    with pytest.raises(InvalidSecurityContextError):
        SecurityContext.for_worker(
            service=worker,
            worker_id=worker_id,
        )
