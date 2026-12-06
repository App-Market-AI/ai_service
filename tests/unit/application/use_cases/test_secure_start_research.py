from unittest.mock import AsyncMock, Mock

import pytest

from src.application.use_cases.secure_start_research import (
    SecureStartResearchService,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity


def build_context(
    tenant_id: int = 125,
    user_id: int = 408,
) -> SecurityContext:
    """Создаёт подтверждённый контекст Backend."""
    return SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        ),
    )


@pytest.fixture
def request_dto():
    """Создаёт DTO для проверки границы авторизации."""
    return Mock(
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
    )


@pytest.fixture
def secure_factory():
    """Создаёт тестовую фабрику защищённых транзакций."""
    return Mock()


@pytest.fixture
def service(secure_factory):
    """Создаёт защищённый прикладной сценарий."""
    return SecureStartResearchService(
        unit_of_work_factory=secure_factory,
        limits_policy=Mock(),
        config=Mock(),
    )


@pytest.mark.asyncio
async def test_secure_start_requires_authentication(
    service,
    request_dto,
    secure_factory,
):
    """Запрещает выполнение без подтверждённой identity."""
    with pytest.raises(UnauthenticatedError):
        await service.execute(
            request_dto,
            security_context=None,
        )

    secure_factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (126, 408),
        (125, 409),
        (126, 409),
    ],
)
async def test_secure_start_rejects_identity_mismatch(
    service,
    request_dto,
    secure_factory,
    tenant_id,
    user_id,
):
    """Запрещает подмену пользовательской identity."""
    with pytest.raises(SecurityIdentityMismatchError):
        await service.execute(
            request_dto,
            security_context=build_context(
                tenant_id,
                user_id,
            ),
        )

    secure_factory.assert_not_called()


@pytest.mark.asyncio
async def test_worker_cannot_start_research(
    service,
    request_dto,
    secure_factory,
):
    """Запрещает Worker выполнять пользовательский StartResearch."""
    context = SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-01",
        ),
        worker_id="worker-01",
    )

    with pytest.raises(SecurityPermissionDeniedError):
        await service.execute(
            request_dto,
            security_context=context,
        )

    secure_factory.assert_not_called()


@pytest.mark.asyncio
async def test_secure_start_binds_same_context(
    service,
    request_dto,
    secure_factory,
    monkeypatch,
):
    """Передаёт одну identity всем транзакциям запроса."""
    context = build_context()

    expected = Mock()

    def create_service(
        *,
        unit_of_work_factory,
        limits_policy,
        config,
    ):
        async def execute(request):
            assert request is request_dto

            # Имитируем исходную и повторную транзакции.
            unit_of_work_factory()
            unit_of_work_factory()

            return expected

        return Mock(
            execute=AsyncMock(
                side_effect=execute,
            ),
        )

    monkeypatch.setattr(
        ("src.application.use_cases.secure_start_research.StartResearchService"),
        create_service,
    )

    result = await service.execute(
        request_dto,
        security_context=context,
    )

    assert result is expected

    assert secure_factory.call_count == 2

    for call in secure_factory.call_args_list:
        assert call.kwargs == {
            "security_context": context,
        }
