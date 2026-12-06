import pytest

from src.domain.security.enums import ServiceKind
from src.domain.security.identity import ServiceIdentity


def test_backend_service_identity():
    """Создаёт идентичность Backend Service."""
    identity = ServiceIdentity(
        service_kind=ServiceKind.BACKEND,
        subject="backend-service",
    )

    assert identity.is_backend
    assert not identity.is_worker


def test_worker_service_identity():
    """Создаёт идентичность AI Worker Service."""
    identity = ServiceIdentity(
        service_kind=ServiceKind.AI_WORKER,
        subject="ai-worker-service",
    )

    assert identity.is_worker
    assert not identity.is_backend


@pytest.mark.parametrize(
    "subject",
    [
        "",
        " ",
        "\t",
        "\n",
        " backend",
        "backend ",
        "backend\x00",
        "backend\nservice",
        "a" * 129,
        None,
        125,
    ],
)
def test_invalid_service_subject(subject):
    """Отклоняет некорректный идентификатор сервиса."""
    with pytest.raises(ValueError):
        ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject=subject,
        )


@pytest.mark.parametrize(
    "service_kind",
    [
        None,
        "backend_service",
        "admin",
        "unknown-service",
        1,
    ],
)
def test_invalid_service_kind(service_kind):
    """Отклоняет неизвестный тип микросервиса."""
    with pytest.raises(ValueError):
        ServiceIdentity(
            service_kind=service_kind,
            subject="backend-service",
        )
