import asyncio
import os
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.application.use_cases.start_research import (
    StartResearchConfig,
    StartResearchService,
)
from src.core import settings
from src.core.research_policy import create_limits_policy
from src.domain.research.capacity import CapacityLimits
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import (
    IdempotencyConflictError,
    PermissionDeniedError,
    ResearchNotFoundError,
    ResourceExhaustedError,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import ResearchLimits
from src.domain.research.validation import (
    ResearchValidationError,
)
from src.infrastructure.postgres.application_unit_of_work import (
    ApplicationPostgresUnitOfWorkFactory,
)
from tests.helpers.postgres_migrations import (
    postgres_config,
    run_alembic,
)
from tests.helpers.shard_capacity import (
    assert_capacity_registry_consistent,
    configure_capacity_limits,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_START_RESEARCH_TESTS") != "1",
        reason="StartResearch tests require PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def session_factory(migration_database):
    """Создаёт фабрику сессий для изолированного PostgreSQL."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    config = postgres_config()

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=config["user"],
        password=config["password"],
        host=config["host"],
        port=config["port"],
        database=migration_database,
    )

    engine = create_async_engine(
        url,
        isolation_level="READ COMMITTED",
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        hide_parameters=True,
    )

    factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
        autoflush=False,
    )

    try:
        yield factory

    finally:
        await engine.dispose()


async def set_tenant_admission(
    uow_factory,
    *,
    tenant_id: int,
    enabled: bool,
):
    """Изменяет admission state в отдельной транзакции."""
    async with uow_factory() as uow:
        await uow.capacity.set_admission_enabled(
            tenant_id=tenant_id,
            enabled=enabled,
            initial_limits=CapacityLimits(
                max_active=5,
                max_pending_admission=20,
                max_outstanding=25,
            ),
        )

        await uow.commit()


@pytest.fixture
def uow_factory(session_factory):
    """Создаёт прикладную фабрику Unit of Work."""
    return ApplicationPostgresUnitOfWorkFactory(
        session_factory,
        statement_timeout_ms=2000,
        lock_timeout_ms=500,
        retention_days=30,
    )


@pytest.fixture
def service(uow_factory):
    """Создаёт настоящий StartResearchService."""
    return StartResearchService(
        unit_of_work_factory=uow_factory,
        limits_policy=create_limits_policy(settings),
        config=StartResearchConfig(
            tenant_limits=CapacityLimits(
                max_active=5,
                max_pending_admission=20,
                max_outstanding=25,
            ),
        ),
    )


@pytest.fixture
def request_dto():
    """Создаёт клиентский запрос исследования."""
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


async def get_registry_counts(
    session_factory,
):
    """Возвращает Run, Event и агрегированные capacity counters."""
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT
                    (
                        SELECT COUNT(*)
                        FROM ai_research_runs
                    ) AS runs,

                    (
                        SELECT COUNT(*)
                        FROM ai_run_events
                    ) AS events,

                    (
                        SELECT COALESCE(SUM(pending_runs), 0)
                        FROM ai_capacity_shard
                    ) AS global_pending,

                    (
                        SELECT COALESCE(SUM(pending_runs), 0)
                        FROM ai_tenant_capacity
                    ) AS tenant_pending
                """
            )
        )

        row = result.one()

        return (
            row.runs,
            row.events,
            row.global_pending,
            row.tenant_pending,
        )


async def test_start_research_creates_durable_run(
    service,
    request_dto,
    session_factory,
    uow_factory,
):
    """Проверяет durable принятие нового исследования."""
    response = await service.execute(
        request_dto,
    )

    assert response.status == ResearchStatus.ACCEPTED

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)

    async with uow_factory() as uow:
        run = await uow.research.get(
            run_id=response.run_id,
            identity=request_dto.identity,
        )

        events = await uow.events.list_after(
            run_id=response.run_id,
            identity=request_dto.identity,
            after_seq=0,
        )

    assert run is not None

    assert run.status == ResearchStatus.ACCEPTED

    assert run.request_id == request_dto.request_id

    assert run.request.payload_hash == (request_dto.payload_hash())

    assert run.event_seq == 1

    assert run.budget.usage.cost_usd == Decimal(0)

    assert len(events) == 1

    assert events[0].event_type.value == "run_accepted"


async def test_sequential_idempotency(
    service,
    request_dto,
    session_factory,
):
    """Проверяет последовательный повтор одного запроса."""
    responses = [await service.execute(request_dto) for _ in range(5)]

    assert len({response.run_id for response in responses}) == 1

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_concurrent_idempotency(
    service,
    request_dto,
    session_factory,
):
    """Проверяет одновременные повторы одного request_id."""
    responses = await asyncio.gather(*(service.execute(request_dto) for _ in range(20)))

    run_ids = {response.run_id for response in responses}

    assert len(run_ids) == 1

    assert all(response.status == ResearchStatus.ACCEPTED for response in responses)

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_changed_query_conflict(
    service,
    request_dto,
    session_factory,
):
    """Запрещает использовать request_id для другого запроса."""
    await service.execute(request_dto)

    changed = replace(
        request_dto,
        query="Analyze Telegram reviews",
    )

    with pytest.raises(IdempotencyConflictError):
        await service.execute(changed)

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_changed_limits_conflict(
    service,
    request_dto,
    session_factory,
):
    """Запрещает изменение бюджета повторного запроса."""
    await service.execute(request_dto)

    changed = replace(
        request_dto,
        limits=replace(
            request_dto.limits,
            max_cost_usd=Decimal("0.04"),
        ),
    )

    with pytest.raises(IdempotencyConflictError):
        await service.execute(changed)

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_equivalent_decimal_limits(
    service,
    request_dto,
    session_factory,
):
    """Проверяет каноническое представление денежных лимитов."""
    first = await service.execute(request_dto)

    equivalent = replace(
        request_dto,
        limits=replace(
            request_dto.limits,
            max_cost_usd=Decimal("0.050000000"),
        ),
    )

    second = await service.execute(equivalent)

    assert first.run_id == second.run_id

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_request_id_is_tenant_scoped(
    service,
    request_dto,
    session_factory,
):
    """Разрешает одинаковый request_id в разных tenants."""
    first = await service.execute(request_dto)

    second_request = replace(
        request_dto,
        identity=ResearchIdentity(
            tenant_id=126,
            user_id=409,
        ),
    )

    second = await service.execute(
        second_request,
    )

    assert first.run_id != second.run_id

    assert await get_registry_counts(
        session_factory,
    ) == (2, 2, 2, 2)


async def test_foreign_user_cannot_replay_request(
    service,
    request_dto,
    session_factory,
):
    """Не возвращает Run другому пользователю tenant."""
    await service.execute(request_dto)

    foreign = replace(
        request_dto,
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=999,
        ),
    )

    with pytest.raises(ResearchNotFoundError):
        await service.execute(foreign)

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_tenant_admission_limit(
    service,
    request_dto,
    session_factory,
):
    """Проверяет запрет превышения tenant pending limit."""
    for _ in range(20):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
            )
        )

    with pytest.raises(ResourceExhaustedError):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
            )
        )

    assert await get_registry_counts(
        session_factory,
    ) == (20, 20, 20, 20)


async def test_replay_when_queue_is_full(
    service,
    request_dto,
    session_factory,
):
    """Возвращает существующий Run при заполненной очереди."""
    original = await service.execute(
        request_dto,
    )

    for _ in range(19):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
            )
        )

    replay = await service.execute(
        request_dto,
    )

    assert replay.run_id == original.run_id

    assert await get_registry_counts(
        session_factory,
    ) == (20, 20, 20, 20)

    with pytest.raises(ResourceExhaustedError):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
            )
        )


async def test_global_admission_limit(
    service,
    request_dto,
    session_factory,
):
    """Проверяет общий admission limit всех capacity shards."""
    async with session_factory.begin() as session:
        await configure_capacity_limits(
            session,
            limits=CapacityLimits(
                max_active=8,
                max_pending_admission=8,
                max_outstanding=16,
            ),
        )

    # Каждый tenant попадает в отдельный shard.
    for tenant_id in range(1, 9):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
                identity=ResearchIdentity(
                    tenant_id=tenant_id,
                    user_id=tenant_id,
                ),
            )
        )

    # Tenant 9 попадает в уже заполненный shard 1.
    with pytest.raises(ResourceExhaustedError):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
                identity=ResearchIdentity(
                    tenant_id=9,
                    user_id=9,
                ),
            )
        )

    assert await get_registry_counts(
        session_factory,
    ) == (8, 8, 8, 8)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_concurrent_admission_limit(
    service,
    request_dto,
    session_factory,
):
    """Проверяет capacity при конкурентном создании Run."""

    async def execute():
        try:
            await service.execute(
                replace(
                    request_dto,
                    request_id=uuid4(),
                )
            )

            return True

        except ResourceExhaustedError:
            return False

    results = await asyncio.gather(*(execute() for _ in range(30)))

    assert results.count(True) == 20
    assert results.count(False) == 10

    assert await get_registry_counts(
        session_factory,
    ) == (20, 20, 20, 20)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_start_research_event_failure_rolls_back(
    service,
    request_dto,
    session_factory,
    monkeypatch,
):
    """Проверяет rollback при ошибке Event Repository."""
    from src.infrastructure.postgres.repositories.research_event_repository import (
        ResearchEventRepository,
    )

    async def fail_append(
        self,
        event,
    ):
        """Имитирует ошибку сохранения события."""
        raise RuntimeError("Synthetic event failure")

    monkeypatch.setattr(
        ResearchEventRepository,
        "append",
        fail_append,
    )

    with pytest.raises(
        RuntimeError,
        match="Synthetic event failure",
    ):
        await service.execute(
            request_dto,
        )

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_retry_after_rollback(
    service,
    request_dto,
    session_factory,
    monkeypatch,
):
    """Разрешает повтор запроса после отката транзакции."""
    from src.infrastructure.postgres.repositories.research_event_repository import (
        ResearchEventRepository,
    )

    original_append = ResearchEventRepository.append

    async def fail_append(
        self,
        event,
    ):
        """Имитирует временную ошибку."""
        raise RuntimeError("Synthetic event failure")

    with monkeypatch.context() as patch:
        patch.setattr(
            ResearchEventRepository,
            "append",
            fail_append,
        )

        with pytest.raises(RuntimeError):
            await service.execute(request_dto)

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)

    assert ResearchEventRepository.append is original_append

    response = await service.execute(request_dto)

    assert response.status == ResearchStatus.ACCEPTED

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_start_research_cancellation(
    service,
    request_dto,
    session_factory,
    monkeypatch,
):
    """Проверяет rollback при отмене до COMMIT."""
    from src.infrastructure.postgres.repositories.research_event_repository import (
        ResearchEventRepository,
    )

    original_append = ResearchEventRepository.append

    ready = asyncio.Event()

    async def blocked_append(
        self,
        event,
    ):
        """Останавливает операцию после записи события."""
        await original_append(
            self,
            event,
        )

        ready.set()

        await asyncio.Event().wait()

    monkeypatch.setattr(
        ResearchEventRepository,
        "append",
        blocked_append,
    )

    task = asyncio.create_task(service.execute(request_dto))

    try:
        await asyncio.wait_for(
            ready.wait(),
            timeout=3,
        )

    finally:
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_replay_ignores_new_limits_policy(
    service,
    request_dto,
    session_factory,
    monkeypatch,
):
    """Не применяет новую budget policy к существующему Run."""
    original = await service.execute(
        request_dto,
    )

    def reject_limits(
        self,
        limits,
    ):
        """Имитирует изменение серверной budget policy."""
        raise ValueError("New budget policy rejects request")

    from src.domain.research.limits import LimitsPolicy

    monkeypatch.setattr(
        LimitsPolicy,
        "resolve",
        reject_limits,
    )

    replay = await service.execute(
        request_dto,
    )

    assert replay.run_id == original.run_id

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_disabled_tenant_cannot_start_research(
    service,
    request_dto,
    session_factory,
    uow_factory,
):
    """Запрещает создание Run заблокированному tenant."""
    await set_tenant_admission(
        uow_factory,
        tenant_id=request_dto.identity.tenant_id,
        enabled=False,
    )

    with pytest.raises(PermissionDeniedError):
        await service.execute(request_dto)

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)


async def test_reenabled_tenant_can_start_research(
    service,
    request_dto,
    session_factory,
    uow_factory,
):
    """Разрешает admission после снятия блокировки."""
    tenant_id = request_dto.identity.tenant_id

    await set_tenant_admission(
        uow_factory,
        tenant_id=tenant_id,
        enabled=False,
    )

    with pytest.raises(PermissionDeniedError):
        await service.execute(request_dto)

    await set_tenant_admission(
        uow_factory,
        tenant_id=tenant_id,
        enabled=True,
    )

    response = await service.execute(
        request_dto,
    )

    assert response.status == ResearchStatus.ACCEPTED

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_disabled_tenant_can_replay_existing_run(
    service,
    request_dto,
    session_factory,
    uow_factory,
):
    """Не блокирует получение существующего Run при replay."""
    original = await service.execute(
        request_dto,
    )

    await set_tenant_admission(
        uow_factory,
        tenant_id=request_dto.identity.tenant_id,
        enabled=False,
    )

    replay = await service.execute(
        request_dto,
    )

    assert replay.run_id == original.run_id

    with pytest.raises(PermissionDeniedError):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
            )
        )

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_tenant_admission_is_isolated(
    service,
    request_dto,
    session_factory,
    uow_factory,
):
    """Проверяет независимость admission разных tenants."""
    await set_tenant_admission(
        uow_factory,
        tenant_id=request_dto.identity.tenant_id,
        enabled=False,
    )

    with pytest.raises(PermissionDeniedError):
        await service.execute(request_dto)

    another_request = replace(
        request_dto,
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=126,
            user_id=409,
        ),
    )

    response = await service.execute(
        another_request,
    )

    assert response.status == ResearchStatus.ACCEPTED

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)


async def test_concurrent_disabled_tenant_admission(
    service,
    request_dto,
    session_factory,
    uow_factory,
):
    """Не принимает новые Run заблокированного tenant."""
    await set_tenant_admission(
        uow_factory,
        tenant_id=request_dto.identity.tenant_id,
        enabled=False,
    )

    async def execute():
        try:
            await service.execute(
                replace(
                    request_dto,
                    request_id=uuid4(),
                )
            )

            return True

        except PermissionDeniedError:
            return False

    results = await asyncio.gather(*(execute() for _ in range(10)))

    assert results.count(True) == 0
    assert results.count(False) == 10

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)


async def test_admission_observes_committed_tenant_block(
    service,
    request_dto,
    session_factory,
    uow_factory,
    monkeypatch,
):
    """Проверяет eligibility после получения row lock."""
    tenant_id = request_dto.identity.tenant_id

    await set_tenant_admission(
        uow_factory,
        tenant_id=tenant_id,
        enabled=True,
    )

    from src.infrastructure.postgres.repositories.capacity import (
        CapacityRepository,
    )

    waiting_for_lock = asyncio.Event()

    original_lock = CapacityRepository.lock_admission

    async def observed_lock(
        self,
        *,
        tenant_id: int,
    ):
        """Фиксирует начало получения shard lock."""
        waiting_for_lock.set()

        await original_lock(
            self,
            tenant_id=tenant_id,
        )

    monkeypatch.setattr(
        CapacityRepository,
        "lock_admission",
        observed_lock,
    )

    task = None

    try:
        async with uow_factory() as admin:
            # Административная транзакция удерживает
            # shard и tenant locks.
            await admin.capacity.set_admission_enabled(
                tenant_id=tenant_id,
                enabled=False,
                initial_limits=CapacityLimits(
                    max_active=5,
                    max_pending_admission=20,
                    max_outstanding=25,
                ),
            )

            task = asyncio.create_task(service.execute(request_dto))

            await asyncio.wait_for(
                waiting_for_lock.wait(),
                timeout=3,
            )

            # После commit StartResearch должен увидеть
            # новое значение admission_enabled.
            await admin.commit()

        with pytest.raises(PermissionDeniedError):
            await task

    finally:
        if task is not None and not task.done():
            task.cancel()

            await asyncio.gather(
                task,
                return_exceptions=True,
            )

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)


async def test_invalid_budget_does_not_create_run(
    service,
    request_dto,
    session_factory,
):
    """Не создаёт Run при превышении hard budget."""
    request_dto = replace(
        request_dto,
        limits=replace(
            request_dto.limits,
            max_cost_usd=Decimal("1.00"),
        ),
    )

    with pytest.raises(ResearchValidationError):
        await service.execute(request_dto)

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)


async def test_invalid_deadline_does_not_create_run(
    service,
    request_dto,
    session_factory,
):
    """Не принимает исследование с чрезмерным deadline."""
    request_dto = replace(
        request_dto,
        limits=replace(
            request_dto.limits,
            deadline_seconds=301,
        ),
    )

    with pytest.raises(ResearchValidationError):
        await service.execute(request_dto)

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)


async def test_invalid_token_budget_does_not_create_run(
    service,
    request_dto,
    session_factory,
):
    """Запрещает превышение серверного token budget."""
    request_dto = replace(
        request_dto,
        limits=replace(
            request_dto.limits,
            max_total_tokens=100_001,
        ),
    )

    with pytest.raises(ResearchValidationError):
        await service.execute(request_dto)

    assert await get_registry_counts(
        session_factory,
    ) == (0, 0, 0, 0)


async def test_saturated_shard_does_not_block_other_shards(
    service,
    request_dto,
    session_factory,
):
    """Изолирует исчерпание capacity одного шарда."""
    async with session_factory.begin() as session:
        await configure_capacity_limits(
            session,
            limits=CapacityLimits(
                max_active=8,
                max_pending_admission=8,
                max_outstanding=16,
            ),
        )

    first_request = replace(
        request_dto,
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
    )

    first_response = await service.execute(
        first_request,
    )

    assert first_response.status == ResearchStatus.ACCEPTED

    # Tenant 133 также принадлежит shard 5.
    same_shard_request = replace(
        request_dto,
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=133,
            user_id=409,
        ),
    )

    with pytest.raises(ResourceExhaustedError):
        await service.execute(
            same_shard_request,
        )

    # Tenant 126 принадлежит shard 6.
    other_shard_request = replace(
        request_dto,
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=126,
            user_id=410,
        ),
    )

    other_response = await service.execute(
        other_shard_request,
    )

    assert other_response.status == ResearchStatus.ACCEPTED

    assert await get_registry_counts(
        session_factory,
    ) == (2, 2, 2, 2)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_concurrent_start_research_across_shards(
    service,
    request_dto,
    session_factory,
):
    """Принимает исследования конкурентно в разных шардах."""
    requests = [
        replace(
            request_dto,
            request_id=uuid4(),
            identity=ResearchIdentity(
                tenant_id=1000 + index,
                user_id=2000 + index,
            ),
        )
        for index in range(8)
    ]

    responses = await asyncio.wait_for(
        asyncio.gather(*(service.execute(request) for request in requests)),
        timeout=10,
    )

    assert len(responses) == 8

    assert len({response.run_id for response in responses}) == 8

    assert all(response.status == ResearchStatus.ACCEPTED for response in responses)

    assert await get_registry_counts(
        session_factory,
    ) == (8, 8, 8, 8)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )

        result = await session.execute(
            text(
                """
                SELECT
                    shard_id,
                    pending_runs
                FROM ai_capacity_shard
                ORDER BY shard_id
                """
            )
        )

        shards = result.all()

    assert len(shards) == 8

    for shard in shards:
        assert shard.pending_runs == 1


async def test_concurrent_idempotency_across_shards(
    service,
    request_dto,
    session_factory,
):
    """Проверяет идемпотентность одновременно в нескольких шардах."""
    shared_request_id = uuid4()

    requests = [
        replace(
            request_dto,
            request_id=shared_request_id,
            identity=ResearchIdentity(
                tenant_id=1000 + index,
                user_id=2000 + index,
            ),
        )
        for index in range(8)
    ]

    async def execute_replays(request):
        """Выполняет первоначальный запрос и его повторы."""
        responses = await asyncio.gather(*(service.execute(request) for _ in range(3)))

        run_ids = {response.run_id for response in responses}

        assert len(run_ids) == 1

        return responses[0].run_id

    run_ids = await asyncio.wait_for(
        asyncio.gather(*(execute_replays(request) for request in requests)),
        timeout=15,
    )

    assert len(set(run_ids)) == 8

    assert await get_registry_counts(
        session_factory,
    ) == (8, 8, 8, 8)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_replay_when_shard_is_full(
    service,
    request_dto,
    session_factory,
):
    """Возвращает существующий Run при исчерпанном shard limit."""
    async with session_factory.begin() as session:
        await configure_capacity_limits(
            session,
            limits=CapacityLimits(
                max_active=8,
                max_pending_admission=8,
                max_outstanding=16,
            ),
        )

    original = await service.execute(
        request_dto,
    )

    replay = await service.execute(
        request_dto,
    )

    assert replay.run_id == original.run_id

    assert replay.status == original.status

    with pytest.raises(ResourceExhaustedError):
        await service.execute(
            replace(
                request_dto,
                request_id=uuid4(),
            )
        )

    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)

    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )


async def test_capacity_audit_detects_wrong_shard_counters(
    service,
    request_dto,
    session_factory,
):
    """Обнаруживает drift даже при правильной глобальной сумме."""
    await service.execute(request_dto)

    tenant_id = request_dto.identity.tenant_id

    async with session_factory() as session:
        await assert_capacity_registry_consistent(session)

    async with session_factory.begin() as session:
        # Получаем фактический shard исследования.
        source_shard_id = (
            await session.execute(
                text(
                    """
                    SELECT shard_id
                    FROM ai_tenant_capacity
                    WHERE tenant_id = :tenant_id
                    """
                ),
                {"tenant_id": tenant_id},
            )
        ).scalar_one()

        # Получаем количество шардов.
        shard_count = (
            await session.execute(
                text(
                    """
                    SELECT shard_count
                    FROM ai_capacity_topology
                    WHERE singleton_id = 1
                    """
                )
            )
        ).scalar_one()

        assert shard_count > 1

        target_shard_id = (source_shard_id + 1) % shard_count

        # Уменьшаем counter исходного шарда.
        await session.execute(
            text(
                """
                UPDATE ai_capacity_shard
                SET pending_runs = pending_runs - 1
                WHERE shard_id = :shard_id
                """
            ),
            {"shard_id": source_shard_id},
        )

        # Искусственно увеличиваем counter другого шарда.
        await session.execute(
            text(
                """
                UPDATE ai_capacity_shard
                SET pending_runs = pending_runs + 1
                WHERE shard_id = :shard_id
                """
            ),
            {"shard_id": target_shard_id},
        )

    # Глобальная сумма counters не изменилась.
    assert await get_registry_counts(
        session_factory,
    ) == (1, 1, 1, 1)

    # Аудит должен обнаружить нарушение согласованности.
    async with session_factory() as session:
        with pytest.raises(AssertionError):
            await assert_capacity_registry_consistent(session)
