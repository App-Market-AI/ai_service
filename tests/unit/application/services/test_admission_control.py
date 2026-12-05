from dataclasses import replace
from decimal import Decimal
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from src.application.ports.capacity_repository import (
    CapacityRepositoryPort,
)
from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.application.services.admission_control import (
    AdmissionControlService,
)
from src.domain.research.capacity import (
    CapacityLimitError,
    CapacityLimits,
)
from src.domain.research.errors import (
    PermissionDeniedError,
    ResourceExhaustedError,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import (
    LimitsPolicy,
    ResearchLimits,
)
from src.domain.research.validation import (
    ResearchValidationError,
)
from src.domain.tenant.admission_policy import (
    AdmissionPolicy,
    TenantAdmissionDisabledError,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
def request_dto():
    """Создаёт запрос нового исследования."""
    return StartResearchDTO(
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        query="Analyze Spotify reviews",
        limits=ResearchLimits(
            max_cost_usd=Decimal("0.05"),
        ),
    )


@pytest.fixture
def tenant_limits():
    """Создаёт ограничения tenant capacity."""
    return CapacityLimits(
        max_active=5,
        max_pending_admission=20,
        max_outstanding=25,
    )


@pytest.fixture
def capacity_repository():
    """Создаёт тестовый Capacity Repository."""
    repository = Mock(
        spec=CapacityRepositoryPort,
    )

    repository.reserve = AsyncMock()

    return repository


@pytest.fixture
def service():
    """Создаёт Admission Control Service."""
    limits_policy = LimitsPolicy(
        default_max_cost_usd=Decimal("0.05"),
        hard_max_cost_usd=Decimal("0.10"),
        default_max_tool_calls=20,
        hard_max_tool_calls=50,
        default_deadline_seconds=120,
        hard_max_deadline_seconds=300,
        default_max_total_tokens=50_000,
        hard_max_total_tokens=100_000,
        default_max_llm_calls=10,
        hard_max_llm_calls=20,
    )

    return AdmissionControlService(
        policy=AdmissionPolicy(
            limits_policy=limits_policy,
        ),
    )


async def test_admit_research(
    service,
    request_dto,
    tenant_limits,
    capacity_repository,
):
    """Проверяет успешное резервирование capacity."""
    limits = await service.admit(
        request=request_dto,
        capacity_repository=capacity_repository,
        tenant_limits=tenant_limits,
    )

    assert limits.max_cost_usd == Decimal("0.05")

    capacity_repository.reserve.assert_awaited_once_with(
        tenant_id=125,
        limits=tenant_limits,
        weight=1,
    )


async def test_invalid_limits_do_not_reserve_capacity(
    service,
    request_dto,
    tenant_limits,
    capacity_repository,
):
    """Не резервирует слот при некорректном бюджете."""
    request_dto = replace(
        request_dto,
        limits=ResearchLimits(
            max_cost_usd=Decimal("0.11"),
        ),
    )

    with pytest.raises(ResearchValidationError):
        await service.admit(
            request=request_dto,
            capacity_repository=capacity_repository,
            tenant_limits=tenant_limits,
        )

    capacity_repository.reserve.assert_not_awaited()


async def test_disabled_tenant_is_permission_denied(
    service,
    request_dto,
    tenant_limits,
    capacity_repository,
):
    """Преобразует запрет admission в прикладную ошибку."""
    capacity_repository.reserve.side_effect = TenantAdmissionDisabledError()

    with pytest.raises(PermissionDeniedError):
        await service.admit(
            request=request_dto,
            capacity_repository=capacity_repository,
            tenant_limits=tenant_limits,
        )


async def test_capacity_exhaustion(
    service,
    request_dto,
    tenant_limits,
    capacity_repository,
):
    """Преобразует исчерпание capacity в RESOURCE_EXHAUSTED."""
    capacity_repository.reserve.side_effect = CapacityLimitError()

    with pytest.raises(ResourceExhaustedError) as exc:
        await service.admit(
            request=request_dto,
            capacity_repository=capacity_repository,
            tenant_limits=tenant_limits,
        )

    assert exc.value.retry_after_seconds == 3


async def test_unexpected_repository_error(
    service,
    request_dto,
    tenant_limits,
    capacity_repository,
):
    """Не маскирует внутренние ошибки как исчерпание capacity."""
    capacity_repository.reserve.side_effect = RuntimeError(
        "Synthetic repository failure"
    )

    with pytest.raises(
        RuntimeError,
        match="Synthetic repository failure",
    ):
        await service.admit(
            request=request_dto,
            capacity_repository=capacity_repository,
            tenant_limits=tenant_limits,
        )
