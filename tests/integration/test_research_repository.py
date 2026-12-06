import asyncio
import os
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.domain.research.capacity import (
    CapacityLimits,
    CapacityOperation,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
)
from src.domain.research.events import (
    ResearchEvent,
    ResearchEventType,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import (
    EffectiveLimits,
    ResearchLimits,
)
from src.domain.research.metrics import ResearchMetric
from src.domain.research.models import (
    ResearchRequest,
    ResearchResult,
)
from src.domain.research.persistence_errors import (
    ResearchConcurrentUpdateError,
    ResearchDataIntegrityError,
    ResearchLockRequiredError,
    UnitOfWorkStateError,
)
from src.domain.research.policies import (
    LeaseLostError,
    ResearchLifecyclePolicy,
)
from src.infrastructure.postgres.repositories.worker_lease import (
    WorkerLeaseRepository,
)
from src.infrastructure.postgres.unit_of_work import (
    PostgresUnitOfWorkFactory,
)
from tests.helpers.postgres_migrations import (
    postgres_config,
    run_alembic,
)
from tests.helpers.shard_capacity import (
    assert_capacity_registry_consistent,
)
from tests.helpers.worker_lease import (
    assert_lease_registry_consistent,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_RESEARCH_REPOSITORY_TESTS") != "1",
        reason="Research repository tests require PostgreSQL",
    ),
]


TENANT_LIMITS = CapacityLimits(
    max_active=5,
    max_pending_admission=20,
    max_outstanding=25,
)


@pytest_asyncio.fixture
async def session_factory(
    migration_database,
):
    """Создаёт Session Factory для изолированной БД."""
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
        pool_size=5,
        max_overflow=5,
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


@pytest.fixture
def uow_factory(session_factory):
    """Создаёт фабрику Unit of Work."""
    return PostgresUnitOfWorkFactory(
        session_factory,
        statement_timeout_ms=2000,
        lock_timeout_ms=500,
        retention_days=30,
    )


def build_research(
    *,
    tenant_id: int = 125,
    user_id: int = 408,
):
    """Создаёт полноценную доменную модель исследования."""
    identity = ResearchIdentity(
        tenant_id=tenant_id,
        user_id=user_id,
    )

    requested_limits = ResearchLimits(
        max_cost_usd=Decimal("0.05"),
        max_tool_calls=20,
        deadline_seconds=120,
        max_total_tokens=50_000,
    )

    dto = StartResearchDTO(
        request_id=uuid4(),
        identity=identity,
        query="Analyze Spotify user reviews",
        limits=requested_limits,
    )

    request = ResearchRequest(
        request_id=dto.request_id,
        identity=identity,
        query=dto.query,
        requested_limits=requested_limits,
        effective_limits=EffectiveLimits(
            max_cost_usd=Decimal("0.05"),
            max_tool_calls=20,
            deadline_seconds=120,
            max_total_tokens=50_000,
            max_llm_calls=10,
        ),
        payload_hash=dto.payload_hash(),
    )

    return ResearchLifecyclePolicy.create(
        run_id=uuid4(),
        request=request,
        now=datetime.now(UTC),
        graph_version="1",
        state_schema_version=1,
        model_policy_version="1",
    )


def build_accepted_event(run):
    """Создаёт начальное durable событие."""
    return ResearchEvent(
        run_id=run.run_id,
        seq=run.event_seq,
        event_type=ResearchEventType.RUN_ACCEPTED,
        payload_json='{"status":"accepted"}',
        created_at=run.created_at,
    )


async def persist_research(
    uow_factory,
    run,
):
    """Атомарно сохраняет Run, capacity и первое событие."""
    async with uow_factory() as uow:
        await uow.capacity.reserve(
            tenant_id=run.tenant_id,
            limits=TENANT_LIMITS,
        )

        await uow.research.create(
            run,
        )

        await uow.events.append(
            build_accepted_event(run),
        )

        await uow.commit()


async def count_records(
    session_factory,
):
    """Возвращает количество сохранённых Run, Event и pending slots."""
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
                    ) AS pending
                """
            )
        )

        row = result.one()

        return (
            row.runs,
            row.events,
            row.pending,
        )


async def test_research_round_trip(
    uow_factory,
):
    """Проверяет сохранение и восстановление Domain Model."""
    original = build_research()

    await persist_research(
        uow_factory,
        original,
    )

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=original.run_id,
            identity=original.identity,
        )

    assert restored == original


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (126, 408),
        (125, 409),
        (126, 409),
    ],
)
async def test_research_owner_isolation(
    uow_factory,
    tenant_id,
    user_id,
):
    """Запрещает чтение чужих исследований."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    identity = ResearchIdentity(
        tenant_id=tenant_id,
        user_id=user_id,
    )

    async with uow_factory() as uow:
        result = await uow.research.get(
            run_id=run.run_id,
            identity=identity,
        )

        locked_result = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=identity,
        )

    assert result is None

    assert locked_result is None


async def test_foreign_owner_cannot_read_events(
    uow_factory,
):
    """Запрещает получение событий чужого Run."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        events = await uow.events.list_after(
            run_id=run.run_id,
            identity=ResearchIdentity(
                tenant_id=run.tenant_id,
                user_id=999,
            ),
            after_seq=0,
        )

    assert events == ()


async def test_find_by_request_id(
    uow_factory,
):
    """Проверяет получение существующего request_id."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        existing = await uow.research.find_by_request_id(
            tenant_id=run.tenant_id,
            request_id=run.request_id,
        )

    assert existing is not None

    assert existing.run_id == run.run_id

    assert existing.identity == run.identity

    assert existing.payload_hash == run.request.payload_hash

    assert existing.status == "accepted"


async def test_idempotency_lookup_is_tenant_scoped(
    uow_factory,
):
    """Проверяет tenant scope ключа идемпотентности."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        existing = await uow.research.find_by_request_id(
            tenant_id=999,
            request_id=run.request_id,
        )

    assert existing is None


async def test_unit_of_work_commit(
    uow_factory,
    session_factory,
):
    """Проверяет атомарный commit связанных Repository."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    counts = await count_records(
        session_factory,
    )

    assert counts == (1, 1, 1)


async def test_unit_of_work_rollback_without_commit(
    uow_factory,
    session_factory,
):
    """Проверяет обязательность явного commit."""
    run = build_research()

    async with uow_factory() as uow:
        await uow.capacity.reserve(
            tenant_id=run.tenant_id,
            limits=TENANT_LIMITS,
        )

        await uow.research.create(run)

        await uow.events.append(
            build_accepted_event(run),
        )

    counts = await count_records(
        session_factory,
    )

    assert counts == (0, 0, 0)


async def test_unit_of_work_exception_rollback(
    uow_factory,
    session_factory,
):
    """Проверяет rollback всех изменений при исключении."""
    run = build_research()

    with pytest.raises(
        RuntimeError,
        match="Synthetic failure",
    ):
        async with uow_factory() as uow:
            await uow.capacity.reserve(
                tenant_id=run.tenant_id,
                limits=TENANT_LIMITS,
            )

            await uow.research.create(run)

            await uow.events.append(
                build_accepted_event(run),
            )

            raise RuntimeError("Synthetic failure")

    assert await count_records(
        session_factory,
    ) == (0, 0, 0)


async def test_explicit_rollback(
    uow_factory,
    session_factory,
):
    """Проверяет явный rollback."""
    run = build_research()

    async with uow_factory() as uow:
        await uow.capacity.reserve(
            tenant_id=run.tenant_id,
            limits=TENANT_LIMITS,
        )

        await uow.research.create(run)

        await uow.rollback()

    assert await count_records(
        session_factory,
    ) == (0, 0, 0)


async def test_uncommitted_research_is_not_visible(
    uow_factory,
):
    """Проверяет невидимость незакоммиченных изменений."""
    run = build_research()

    async with uow_factory() as first:
        await first.research.create(run)

        async with uow_factory() as second:
            result = await second.research.get(
                run_id=run.run_id,
                identity=run.identity,
            )

            assert result is None

        await first.rollback()


async def test_research_row_lock(
    uow_factory,
):
    """Проверяет блокировку Run между транзакциями."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as first:
        locked = await first.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert locked is not None

        with pytest.raises(DBAPIError) as exc:
            async with uow_factory() as second:
                await second.research.get_for_update(
                    run_id=run.run_id,
                    identity=run.identity,
                )

        assert (
            getattr(
                exc.value.orig,
                "sqlstate",
                None,
            )
            == "55P03"
        )

        await first.rollback()


async def test_row_lock_released_after_rollback(
    uow_factory,
):
    """Проверяет освобождение row lock."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as first:
        locked = await first.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert locked is not None

        await first.rollback()

    async with uow_factory() as second:
        locked = await second.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert locked == run


async def claim_research(
    uow_factory,
    run,
):
    """Создаёт RUNNING snapshot для тестирования Worker."""
    from src.domain.research.capacity import (
        CapacityOperation,
    )

    async with uow_factory() as uow:
        locked_capacity = await uow.capacity.lock_pair(
            tenant_id=run.tenant_id,
        )

        current = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert current is not None

        now = await uow.research.database_now()

        updated = ResearchLifecyclePolicy.claim(
            current,
            worker_id="worker-01",
            now=now,
            lease_seconds=60,
            max_attempts=3,
        )

        await uow.capacity.apply(
            locked_capacity,
            CapacityOperation.CLAIM,
        )

        await uow.research.update(
            previous=current,
            updated=updated,
        )

        await uow.events.append(
            ResearchEvent(
                run_id=updated.run_id,
                seq=updated.event_seq,
                event_type=ResearchEventType.RUN_STARTED,
                payload_json='{"status":"running"}',
                created_at=now,
            )
        )

        await uow.commit()

    return updated


async def test_valid_worker_lease(
    uow_factory,
):
    """Проверяет доступ действующего Worker к Run."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        current = await uow.research.get_for_worker_update(
            run_id=running.run_id,
            tenant_id=running.tenant_id,
            worker_id="worker-01",
            fence=running.fence,
        )

    assert current == running


async def test_stale_worker_fence(
    uow_factory,
):
    """Запрещает запись Worker с устаревшим fence."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    with pytest.raises(LeaseLostError):
        async with uow_factory() as uow:
            await uow.research.get_for_worker_update(
                run_id=running.run_id,
                tenant_id=running.tenant_id,
                worker_id="worker-01",
                fence=running.fence - 1,
            )


async def test_wrong_worker_is_rejected(
    uow_factory,
):
    """Запрещает доступ другому Worker."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    with pytest.raises(LeaseLostError):
        async with uow_factory() as uow:
            await uow.research.get_for_worker_update(
                run_id=running.run_id,
                tenant_id=running.tenant_id,
                worker_id="worker-02",
                fence=running.fence,
            )


async def test_expired_worker_lease(
    uow_factory,
    session_factory,
):
    """Запрещает запись Worker после истечения lease."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    async with session_factory.begin() as session:
        await session.execute(
            text(
                """
                UPDATE ai_run_leases
                SET
                    heartbeat_at =
                        clock_timestamp() - interval '60 seconds',
                    lease_until =
                        clock_timestamp() - interval '30 seconds'
                WHERE run_id = :run_id
                """
            ),
            {
                "run_id": running.run_id,
            },
        )

    with pytest.raises(LeaseLostError):
        async with uow_factory() as uow:
            await uow.research.get_for_worker_update(
                run_id=running.run_id,
                tenant_id=running.tenant_id,
                worker_id="worker-01",
                fence=running.fence,
            )


async def test_event_requires_parent_lock(
    uow_factory,
):
    """Запрещает запись события без блокировки Run."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        with pytest.raises(
            ResearchLockRequiredError,
        ):
            await uow.events.append(
                build_accepted_event(run),
            )


async def test_event_sequence_mismatch(
    uow_factory,
):
    """Запрещает событие с неверным sequence."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        current = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert current is not None

        event = ResearchEvent(
            run_id=run.run_id,
            seq=2,
            event_type=ResearchEventType.WARNING,
            payload_json="{}",
            created_at=datetime.now(UTC),
        )

        with pytest.raises(
            ResearchDataIntegrityError,
            match="sequence mismatch",
        ):
            await uow.events.append(event)


async def test_event_repository_replay(
    uow_factory,
):
    """Проверяет чтение упорядоченных durable событий."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    await claim_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        events = await uow.events.list_after(
            run_id=run.run_id,
            identity=run.identity,
            after_seq=0,
        )

        later_events = await uow.events.list_after(
            run_id=run.run_id,
            identity=run.identity,
            after_seq=1,
        )

    assert [event.seq for event in events] == [1, 2]

    assert [event.seq for event in later_events] == [2]


async def test_metric_repository_round_trip(
    uow_factory,
):
    """Проверяет точное сохранение аналитического факта."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    metric = ResearchMetric(
        run_id=running.run_id,
        metric_id="spotify_average_rating",
        name="average_rating",
        value_decimal="2.550000000000",
        unit="stars",
        app_id="com.spotify.music",
        country="us",
        language="en",
        source_rpc="GetAppReviewSummary",
        data_version="version-1",
        observed_at=datetime.now(UTC),
    )

    async with uow_factory() as uow:
        await uow.research.get_for_worker_update(
            run_id=running.run_id,
            tenant_id=running.tenant_id,
            worker_id="worker-01",
            fence=running.fence,
        )

        await uow.metrics.add(metric)

        await uow.commit()

    async with uow_factory() as uow:
        metrics = await uow.metrics.list_by_run(
            run_id=running.run_id,
            identity=running.identity,
        )

        foreign_metrics = await uow.metrics.list_by_run(
            run_id=running.run_id,
            identity=ResearchIdentity(
                tenant_id=999,
                user_id=999,
            ),
        )

    assert metrics == (metric,)

    assert foreign_metrics == ()


async def test_terminal_result_round_trip(
    uow_factory,
):
    """Проверяет сохранение CANCELLED Run и Usage."""
    from src.domain.research.capacity import (
        CapacityOperation,
    )

    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        locked_capacity = await uow.capacity.lock_pair(
            tenant_id=run.tenant_id,
        )

        current = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert current is not None

        now = await uow.research.database_now()

        updated = ResearchLifecyclePolicy.request_cancel(
            current,
            now=now,
        )

        await uow.capacity.apply(
            locked_capacity,
            CapacityOperation.RELEASE_PENDING,
        )

        await uow.research.update(
            previous=current,
            updated=updated,
        )

        await uow.results.save(
            updated,
        )

        await uow.events.append(
            ResearchEvent(
                run_id=updated.run_id,
                seq=updated.event_seq,
                event_type=ResearchEventType.RUN_FINISHED,
                payload_json='{"status":"cancelled"}',
                created_at=now,
            )
        )

        await uow.commit()

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=run.run_id,
            identity=run.identity,
        )

    assert restored == updated

    assert restored is not None

    assert restored.status.value == "cancelled"

    assert restored.result is not None

    assert restored.result.answer_json is None


async def test_stale_snapshot_update_is_rejected(
    uow_factory,
):
    """Запрещает сохранение устаревшего snapshot."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        current = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert current is not None

        stale = replace(
            current,
            event_seq=current.event_seq + 1,
        )

        with pytest.raises(
            ResearchConcurrentUpdateError,
        ):
            await uow.research.update(
                previous=stale,
                updated=stale,
            )


async def test_unit_of_work_cancellation(
    uow_factory,
    session_factory,
):
    """Проверяет rollback незавершённой транзакции."""
    run = build_research()

    ready = asyncio.Event()

    async def execute():
        async with uow_factory() as uow:
            await uow.capacity.reserve(
                tenant_id=run.tenant_id,
                limits=TENANT_LIMITS,
            )

            await uow.research.create(run)

            await uow.events.append(
                build_accepted_event(run),
            )

            ready.set()

            await asyncio.Event().wait()

    task = asyncio.create_task(execute())

    try:
        await asyncio.wait_for(
            ready.wait(),
            timeout=5,
        )

    finally:
        task.cancel()

        with pytest.raises(
            asyncio.CancelledError,
        ):
            await task

    assert await count_records(
        session_factory,
    ) == (0, 0, 0)


async def test_uow_cannot_be_reused(
    uow_factory,
):
    """Запрещает повторное открытие завершённого UoW."""
    uow = uow_factory()

    async with uow:
        await uow.rollback()

    with pytest.raises(
        UnitOfWorkStateError,
    ):
        async with uow:
            pass


async def test_uow_repository_requires_active_context(
    uow_factory,
):
    """Запрещает получение Repository вне транзакции."""
    uow = uow_factory()

    with pytest.raises(
        UnitOfWorkStateError,
    ):
        _ = uow.research


async def test_uow_repository_after_commit(
    uow_factory,
):
    """Запрещает новые операции после commit."""
    async with uow_factory() as uow:
        await uow.commit()

        with pytest.raises(
            UnitOfWorkStateError,
        ):
            _ = uow.research


async def test_uow_double_commit_is_rejected(
    uow_factory,
):
    """Запрещает повторный commit."""
    async with uow_factory() as uow:
        await uow.commit()

        with pytest.raises(
            UnitOfWorkStateError,
        ):
            await uow.commit()


import ast
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]


def test_repositories_do_not_manage_transactions():
    """Запрещает Repository самостоятельно завершать транзакции."""
    repositories_path = (
        ROOT_DIR / "src" / "infrastructure" / "postgres" / "repositories"
    )

    forbidden_methods = {
        "commit",
        "rollback",
        "begin",
        "begin_nested",
        "close",
    }

    violations = []

    for path in repositories_path.rglob("*.py"):
        tree = ast.parse(
            path.read_text(
                encoding="utf-8",
            )
        )

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue

            if not isinstance(
                node.func,
                ast.Attribute,
            ):
                continue

            if node.func.attr in forbidden_methods:
                violations.append(f"{path.name}:{node.lineno}: {node.func.attr}")

    assert not violations, "Repository transaction boundary violations: " + ", ".join(
        violations
    )


async def test_disabled_tenant_can_claim_existing_run(
    uow_factory,
):
    """Не блокирует выполнение ранее принятого исследования."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        await uow.capacity.set_admission_enabled(
            tenant_id=run.tenant_id,
            enabled=False,
            initial_limits=TENANT_LIMITS,
        )

        await uow.commit()

    running = await claim_research(
        uow_factory,
        run,
    )

    assert running.status.value == "running"

    assert running.lease is not None


async def test_claim_creates_separate_worker_lease(
    uow_factory,
    session_factory,
):
    """Проверяет создание отдельной Lease при Claim."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    assert running.lease is not None

    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT
                    worker_id,
                    fence,
                    lease_until,
                    heartbeat_at
                FROM ai_run_leases
                WHERE run_id = :run_id
                """
            ),
            {
                "run_id": running.run_id,
            },
        )

        lease = result.one()

    assert lease.worker_id == running.lease.worker_id

    assert lease.fence == running.fence

    assert lease.lease_until == running.lease.expires_at

    assert lease.heartbeat_at < lease.lease_until


async def test_accepted_run_has_no_worker_lease(
    uow_factory,
    session_factory,
):
    """Не создаёт Lease до назначения Worker."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT COUNT(*)
                FROM ai_run_leases
                WHERE run_id = :run_id
                """
            ),
            {
                "run_id": run.run_id,
            },
        )

        assert result.scalar_one() == 0


async def test_running_research_round_trip_with_lease(
    uow_factory,
):
    """Восстанавливает RUNNING snapshot из двух таблиц."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=running.run_id,
            identity=running.identity,
        )

    assert restored == running


async def test_worker_lease_requires_parent_lock(
    session_factory,
):
    """Запрещает блокировку Lease без блокировки Run."""
    async with session_factory.begin() as session:
        repository = WorkerLeaseRepository(
            session,
        )

        with pytest.raises(
            ResearchLockRequiredError,
        ):
            await repository.get_for_update(
                uuid4(),
            )


async def test_failed_worker_authorization_revokes_write_guard(
    uow_factory,
):
    """Не разрешает дочернюю запись после ошибки владения."""
    run = build_research()

    await persist_research(
        uow_factory,
        run,
    )

    running = await claim_research(
        uow_factory,
        run,
    )

    async with uow_factory() as uow:
        with pytest.raises(LeaseLostError):
            await uow.research.get_for_worker_update(
                run_id=running.run_id,
                tenant_id=running.tenant_id,
                worker_id="foreign-worker",
                fence=running.fence,
            )

        with pytest.raises(
            ResearchLockRequiredError,
        ):
            await uow.research.update(
                previous=running,
                updated=running,
            )


async def test_lease_registry_consistency(
    uow_factory,
    session_factory,
):
    """Проверяет согласованность ACCEPTED и RUNNING Run."""
    accepted = build_research()

    running_candidate = build_research()

    await persist_research(
        uow_factory,
        accepted,
    )

    await persist_research(
        uow_factory,
        running_candidate,
    )

    await claim_research(
        uow_factory,
        running_candidate,
    )

    async with session_factory() as session:
        await assert_lease_registry_consistent(
            session,
        )


async def get_worker_lease_row(
    session_factory,
    run_id,
):
    """Возвращает сохранённую запись Worker Lease."""
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT
                    run_id,
                    worker_id,
                    fence,
                    lease_until,
                    heartbeat_at
                FROM ai_run_leases
                WHERE run_id = :run_id
                """
            ),
            {"run_id": run_id},
        )

        return result.mappings().one_or_none()


async def expire_worker_lease(
    session_factory,
    run_id,
):
    """Подготавливает просроченную Lease в тестовой БД."""
    async with session_factory.begin() as session:
        await session.execute(
            text(
                """
                UPDATE ai_run_leases
                SET
                    heartbeat_at =
                        clock_timestamp() - interval '60 seconds',
                    lease_until =
                        clock_timestamp() - interval '30 seconds'
                WHERE run_id = :run_id
                """
            ),
            {"run_id": run_id},
        )


async def assert_research_registry_consistent(
    session_factory,
):
    """Проверяет согласованность Research Registry."""
    async with session_factory() as session:
        await assert_capacity_registry_consistent(
            session,
        )

        await assert_lease_registry_consistent(
            session,
        )


async def recover_research(
    uow_factory,
    run,
    *,
    commit: bool = True,
):
    """Восстанавливает исследование после потери Worker."""
    async with uow_factory() as uow:
        locked_capacity = await uow.capacity.lock_pair(
            tenant_id=run.tenant_id,
        )

        current = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert current is not None

        now = await uow.research.database_now()

        updated = ResearchLifecyclePolicy.recover(
            current,
            now=now,
            max_attempts=3,
            backoff_seconds=0,
        )

        assert updated.status == ResearchStatus.ACCEPTED

        await uow.capacity.apply(
            locked_capacity,
            CapacityOperation.REQUEUE,
        )

        await uow.research.update(
            previous=current,
            updated=updated,
        )

        await uow.events.append(
            ResearchEvent(
                run_id=updated.run_id,
                seq=updated.event_seq,
                event_type=ResearchEventType.RUN_REQUEUED,
                payload_json='{"status":"accepted"}',
                created_at=now,
            )
        )

        if commit:
            await uow.commit()

    return updated


async def test_recovery_removes_worker_lease(
    uow_factory,
    session_factory,
):
    """Удаляет просроченную Lease при восстановлении Run."""
    run = build_research()

    await persist_research(uow_factory, run)

    running = await claim_research(
        uow_factory,
        run,
    )

    await expire_worker_lease(
        session_factory,
        running.run_id,
    )

    recovered = await recover_research(
        uow_factory,
        running,
    )

    assert recovered.status == ResearchStatus.ACCEPTED

    assert recovered.lease is None

    assert recovered.fence == running.fence

    assert recovered.attempt == running.attempt

    assert recovered.event_seq == running.event_seq + 1

    lease = await get_worker_lease_row(
        session_factory,
        recovered.run_id,
    )

    assert lease is None

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=recovered.run_id,
            identity=recovered.identity,
        )

    assert restored == recovered

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_reclaim_increments_worker_fence(
    uow_factory,
    session_factory,
):
    """Назначает новое поколение после Recovery."""
    run = build_research()

    await persist_research(uow_factory, run)

    first = await claim_research(
        uow_factory,
        run,
    )

    await expire_worker_lease(
        session_factory,
        first.run_id,
    )

    recovered = await recover_research(
        uow_factory,
        first,
    )

    second = await claim_research(
        uow_factory,
        recovered,
    )

    assert first.fence == 1

    assert recovered.fence == 1

    assert second.fence == 2

    assert second.attempt == 2

    assert second.lease is not None

    assert second.lease.fence == second.fence

    lease = await get_worker_lease_row(
        session_factory,
        second.run_id,
    )

    assert lease is not None

    assert lease["fence"] == 2

    assert lease["lease_until"] == second.lease.expires_at

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_old_worker_fence_rejected_after_reclaim(
    uow_factory,
    session_factory,
):
    """Отклоняет старое поколение даже при одинаковом Worker ID."""
    run = build_research()

    await persist_research(uow_factory, run)

    first = await claim_research(
        uow_factory,
        run,
    )

    await expire_worker_lease(
        session_factory,
        first.run_id,
    )

    recovered = await recover_research(
        uow_factory,
        first,
    )

    second = await claim_research(
        uow_factory,
        recovered,
    )

    assert first.lease is not None
    assert second.lease is not None

    assert first.lease.worker_id == second.lease.worker_id

    assert first.fence != second.fence

    with pytest.raises(LeaseLostError):
        async with uow_factory() as uow:
            await uow.research.get_for_worker_update(
                run_id=second.run_id,
                tenant_id=second.tenant_id,
                worker_id=first.lease.worker_id,
                fence=first.fence,
            )

    async with uow_factory() as uow:
        current = await uow.research.get_for_worker_update(
            run_id=second.run_id,
            tenant_id=second.tenant_id,
            worker_id=second.lease.worker_id,
            fence=second.fence,
        )

    assert current == second

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_heartbeat_updates_separate_lease(
    uow_factory,
    session_factory,
):
    """Продлевает действующую Lease без изменения поколения."""
    run = build_research()

    await persist_research(uow_factory, run)

    running = await claim_research(
        uow_factory,
        run,
    )

    assert running.lease is not None

    before = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    assert before is not None

    async with uow_factory() as uow:
        current = await uow.research.get_for_worker_update(
            run_id=running.run_id,
            tenant_id=running.tenant_id,
            worker_id=running.lease.worker_id,
            fence=running.fence,
        )

        now = await uow.research.database_now()

        updated = ResearchLifecyclePolicy.heartbeat(
            current,
            worker_id=running.lease.worker_id,
            fence=running.fence,
            now=now,
            lease_seconds=90,
        )

        await uow.research.update(
            previous=current,
            updated=updated,
        )

        await uow.commit()

    after = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    assert after is not None

    assert after["lease_until"] > before["lease_until"]

    assert after["heartbeat_at"] >= before["heartbeat_at"]

    assert after["fence"] == before["fence"]

    assert after["worker_id"] == before["worker_id"]

    assert after["lease_until"] <= running.deadline_at

    assert updated.event_seq == running.event_seq

    assert updated.attempt == running.attempt

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_expired_lease_cannot_be_extended(
    uow_factory,
    session_factory,
):
    """Не позволяет Worker восстановить истёкшее владение."""
    run = build_research()

    await persist_research(uow_factory, run)

    running = await claim_research(
        uow_factory,
        run,
    )

    assert running.lease is not None

    await expire_worker_lease(
        session_factory,
        running.run_id,
    )

    before = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    with pytest.raises(LeaseLostError):
        async with uow_factory() as uow:
            await uow.research.get_for_worker_update(
                run_id=running.run_id,
                tenant_id=running.tenant_id,
                worker_id=running.lease.worker_id,
                fence=running.fence,
            )

    after = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    assert before == after

    await assert_research_registry_consistent(
        session_factory,
    )


async def finalize_running_research(
    uow_factory,
    run,
    *,
    commit: bool = True,
):
    """Атомарно завершает работающий ResearchRun."""
    assert run.lease is not None

    async with uow_factory() as uow:
        locked_capacity = await uow.capacity.lock_pair(
            tenant_id=run.tenant_id,
        )

        current = await uow.research.get_for_worker_update(
            run_id=run.run_id,
            tenant_id=run.tenant_id,
            worker_id=run.lease.worker_id,
            fence=run.fence,
        )

        now = await uow.research.database_now()

        updated = ResearchLifecyclePolicy.finalize(
            current,
            worker_id=run.lease.worker_id,
            fence=run.fence,
            result=ResearchResult(
                status=ResearchStatus.FAILED,
                error_code=ResearchErrorCode.INTERNAL_ERROR,
            ),
            now=now,
        )

        await uow.capacity.apply(
            locked_capacity,
            CapacityOperation.RELEASE_ACTIVE,
        )

        await uow.research.update(
            previous=current,
            updated=updated,
        )

        await uow.results.save(updated)

        await uow.events.append(
            ResearchEvent(
                run_id=updated.run_id,
                seq=updated.event_seq,
                event_type=ResearchEventType.RUN_FINISHED,
                payload_json='{"status":"failed"}',
                created_at=now,
            )
        )

        if commit:
            await uow.commit()

    return updated


async def test_finalization_removes_worker_lease(
    uow_factory,
    session_factory,
):
    """Удаляет Lease при терминальном переходе RUNNING."""
    run = build_research()

    await persist_research(uow_factory, run)

    running = await claim_research(
        uow_factory,
        run,
    )

    finished = await finalize_running_research(
        uow_factory,
        running,
    )

    assert finished.status == ResearchStatus.FAILED

    assert finished.lease is None

    assert finished.fence == running.fence

    assert finished.attempt == running.attempt

    assert finished.result is not None

    assert finished.finished_at is not None

    assert (
        await get_worker_lease_row(
            session_factory,
            finished.run_id,
        )
        is None
    )

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=finished.run_id,
            identity=finished.identity,
        )

    assert restored == finished

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_claim_rollback_removes_created_lease(
    uow_factory,
    session_factory,
):
    """Откатывает создание Lease вместе с Claim."""
    run = build_research()

    await persist_research(uow_factory, run)

    async with uow_factory() as uow:
        locked_capacity = await uow.capacity.lock_pair(
            tenant_id=run.tenant_id,
        )

        current = await uow.research.get_for_update(
            run_id=run.run_id,
            identity=run.identity,
        )

        assert current is not None

        now = await uow.research.database_now()

        updated = ResearchLifecyclePolicy.claim(
            current,
            worker_id="worker-01",
            now=now,
            lease_seconds=60,
            max_attempts=3,
        )

        await uow.capacity.apply(
            locked_capacity,
            CapacityOperation.CLAIM,
        )

        await uow.research.update(
            previous=current,
            updated=updated,
        )

        await uow.events.append(
            ResearchEvent(
                run_id=updated.run_id,
                seq=updated.event_seq,
                event_type=ResearchEventType.RUN_STARTED,
                payload_json='{"status":"running"}',
                created_at=now,
            )
        )

        # Намеренно не выполняем commit.

    assert (
        await get_worker_lease_row(
            session_factory,
            run.run_id,
        )
        is None
    )

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=run.run_id,
            identity=run.identity,
        )

    assert restored == run

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_finalization_rollback_preserves_lease(
    uow_factory,
    session_factory,
):
    """Восстанавливает Lease после отката Finalization."""
    run = build_research()

    await persist_research(uow_factory, run)

    running = await claim_research(
        uow_factory,
        run,
    )

    before = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    finished = await finalize_running_research(
        uow_factory,
        running,
        commit=False,
    )

    assert finished.status == ResearchStatus.FAILED

    after = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    assert before is not None

    assert after == before

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=running.run_id,
            identity=running.identity,
        )

    assert restored == running

    async with session_factory() as session:
        result_count = await session.scalar(
            text(
                """
                SELECT COUNT(*)
                FROM ai_run_results
                WHERE run_id = :run_id
                """
            ),
            {"run_id": running.run_id},
        )

    assert result_count == 0

    await assert_research_registry_consistent(
        session_factory,
    )


async def test_recovery_rollback_preserves_expired_lease(
    uow_factory,
    session_factory,
):
    """Сохраняет исходное владение при откате Recovery."""
    run = build_research()

    await persist_research(uow_factory, run)

    running = await claim_research(
        uow_factory,
        run,
    )

    await expire_worker_lease(
        session_factory,
        running.run_id,
    )

    before = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    recovered = await recover_research(
        uow_factory,
        running,
        commit=False,
    )

    assert recovered.status == ResearchStatus.ACCEPTED

    after = await get_worker_lease_row(
        session_factory,
        running.run_id,
    )

    assert before is not None

    assert after == before

    async with uow_factory() as uow:
        restored = await uow.research.get(
            run_id=running.run_id,
            identity=running.identity,
        )

    assert restored is not None

    assert restored.status == ResearchStatus.RUNNING

    assert restored.fence == running.fence

    assert restored.lease is not None

    assert restored.lease.expires_at == before["lease_until"]

    await assert_research_registry_consistent(
        session_factory,
    )
