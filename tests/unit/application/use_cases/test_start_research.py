from decimal import Decimal
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from src.application.ports.research_repository import (
    ExistingResearch,
)
from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.application.use_cases.start_research import (
    StartResearchConfig,
    StartResearchService,
)
from src.domain.research.capacity import (
    CapacityLimitError,
    CapacityLimits,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import (
    IdempotencyConflictError,
    ResearchNotFoundError,
    ResourceExhaustedError,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import LimitsPolicy, ResearchLimits


@pytest.fixture
def request_dto():
    """Создаёт корректный запрос исследования."""
    return StartResearchDTO(
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        query="Analyze Spotify reviews",
        limits=ResearchLimits(
            max_cost_usd=Decimal("0.05"),
            max_tool_calls=20,
            deadline_seconds=120,
            max_total_tokens=50_000,
        ),
    )


@pytest.fixture
def config():
    """Создаёт конфигурацию StartResearch."""
    return StartResearchConfig(
        tenant_limits=CapacityLimits(
            max_active=5,
            max_pending_admission=20,
            max_outstanding=25,
        ),
    )


@pytest.fixture
def uow():
    """Создаёт тестовый Unit of Work."""
    instance = Mock()

    instance.__aenter__ = AsyncMock(
        return_value=instance,
    )

    instance.__aexit__ = AsyncMock(
        return_value=None,
    )

    instance.research = Mock()

    instance.research.find_by_request_id = AsyncMock(
        return_value=None,
    )

    instance.research.create = AsyncMock()

    instance.capacity = Mock()

    instance.capacity.lock_admission = AsyncMock()

    instance.capacity.reserve = AsyncMock()

    instance.events = Mock()

    instance.events.append = AsyncMock()

    instance.commit = AsyncMock()

    return instance


@pytest.fixture
def limits_policy():
    """Создаёт типизированную тестовую политику лимитов."""
    return Mock(
        spec=LimitsPolicy,
    )


@pytest.fixture
def service(
    uow,
    limits_policy,
    config,
):
    """Создаёт StartResearch Application Service."""
    return StartResearchService(
        unit_of_work_factory=lambda: uow,
        limits_policy=limits_policy,
        config=config,
    )


def build_existing(
    request_dto,
    *,
    identity=None,
    payload_hash=None,
):
    """Создаёт snapshot существующего исследования."""
    return ExistingResearch(
        run_id=uuid4(),
        request_id=request_dto.request_id,
        identity=identity or request_dto.identity,
        payload_hash=(
            payload_hash if payload_hash is not None else request_dto.payload_hash()
        ),
        payload_schema_version=1,
        status="accepted",
    )


@pytest.mark.asyncio
async def test_idempotent_replay(
    service,
    uow,
    request_dto,
    limits_policy,
):
    """Возвращает существующий Run без резервирования capacity."""
    existing = build_existing(request_dto)

    uow.research.find_by_request_id.return_value = existing

    response = await service.execute(
        request_dto,
    )

    assert response.run_id == existing.run_id
    assert response.status == ResearchStatus.ACCEPTED

    uow.capacity.lock_admission.assert_not_awaited()
    uow.capacity.reserve.assert_not_awaited()

    uow.research.create.assert_not_awaited()
    uow.events.append.assert_not_awaited()

    limits_policy.resolve.assert_not_called()

    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_idempotency_payload_conflict(
    service,
    uow,
    request_dto,
):
    """Запрещает повтор request_id с изменённым payload."""
    existing = build_existing(
        request_dto,
        payload_hash=b"x" * 32,
    )

    uow.research.find_by_request_id.return_value = existing

    with pytest.raises(IdempotencyConflictError):
        await service.execute(request_dto)

    uow.capacity.reserve.assert_not_awaited()
    uow.research.create.assert_not_awaited()
    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_foreign_owner_is_not_found(
    service,
    uow,
    request_dto,
):
    """Не раскрывает чужой Run внутри tenant."""
    existing = build_existing(
        request_dto,
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=999,
        ),
        payload_hash=b"x" * 32,
    )

    uow.research.find_by_request_id.return_value = existing

    with pytest.raises(ResearchNotFoundError):
        await service.execute(request_dto)

    uow.capacity.reserve.assert_not_awaited()
    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrent_replay_after_lock(
    service,
    uow,
    request_dto,
    limits_policy,
):
    """Возвращает Run, созданный конкурентной транзакцией."""
    existing = build_existing(request_dto)

    uow.research.find_by_request_id.side_effect = [
        None,
        existing,
    ]

    response = await service.execute(
        request_dto,
    )

    assert response.run_id == existing.run_id

    assert uow.research.find_by_request_id.await_count == 2

    uow.capacity.lock_admission.assert_awaited_once_with(
        tenant_id=request_dto.identity.tenant_id,
    )

    uow.capacity.reserve.assert_not_awaited()
    uow.research.create.assert_not_awaited()

    limits_policy.resolve.assert_not_called()

    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_capacity_exhausted(
    service,
    uow,
    request_dto,
    limits_policy,
):
    """Преобразует исчерпание capacity в прикладную ошибку."""
    uow.capacity.reserve.side_effect = CapacityLimitError(
        "Admission capacity exhausted"
    )

    with pytest.raises(ResourceExhaustedError):
        await service.execute(request_dto)

    limits_policy.resolve.assert_called_once()

    uow.research.create.assert_not_awaited()
    uow.events.append.assert_not_awaited()
    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_new_research(
    service,
    uow,
    request_dto,
    limits_policy,
):
    """Проверяет создание Run, бюджета и события."""
    from datetime import UTC, datetime

    from src.domain.research.limits import EffectiveLimits

    limits_policy.resolve.return_value = EffectiveLimits(
        max_cost_usd=Decimal("0.05"),
        max_tool_calls=20,
        deadline_seconds=120,
        max_total_tokens=50_000,
        max_llm_calls=10,
    )

    uow.research.database_now = AsyncMock(
        return_value=datetime.now(UTC),
    )

    response = await service.execute(request_dto)

    uow.capacity.lock_admission.assert_awaited_once_with(
        tenant_id=request_dto.identity.tenant_id,
    )
    uow.capacity.reserve.assert_awaited_once()

    uow.research.create.assert_awaited_once()
    uow.events.append.assert_awaited_once()

    uow.commit.assert_awaited_once()

    run = uow.research.create.await_args.args[0]

    event = uow.events.append.await_args.args[0]

    assert response.run_id == run.run_id

    assert run.status == ResearchStatus.ACCEPTED

    assert run.event_seq == 1

    assert run.attempt == 0
    assert run.fence == 0
    assert run.lease is None

    assert run.budget.usage.cost_usd == Decimal(0)

    assert run.budget.usage.llm_calls == 0

    assert event.run_id == run.run_id

    assert event.seq == 1

    assert event.event_type.value == "run_accepted"
