import asyncio
import os
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatItemDTO,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import (
    build_claim,
    create_claim_adapter,
    create_heartbeat_adapter,
    execute_claim,
    open_execution_pool,
    prepare_execution_database,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)


@pytest_asyncio.fixture
async def heartbeat_database(
    migration_database,
):
    """Подготавливает БД для Claim и Heartbeat."""
    async with prepare_execution_database(
        migration_database,
        roles=(
            PostgresRuntimeRole.CLAIM,
            PostgresRuntimeRole.EXECUTION,
        ),
    ) as (connection, passwords):
        yield (
            migration_database,
            connection,
            passwords,
        )


@pytest_asyncio.fixture
async def heartbeat_claim_pool(
    heartbeat_database,
):
    """Создаёт пул назначения тестовых исследований."""
    database, _, passwords = heartbeat_database

    async with open_execution_pool(
        database=database,
        role=PostgresRuntimeRole.CLAIM,
        password=passwords[PostgresRuntimeRole.CLAIM],
    ) as postgres:
        yield postgres


@pytest_asyncio.fixture
async def heartbeat_execution_pool(
    heartbeat_database,
):
    """Создаёт защищённый execution runtime pool."""
    database, _, passwords = heartbeat_database

    async with open_execution_pool(
        database=database,
        role=PostgresRuntimeRole.EXECUTION,
        password=passwords[PostgresRuntimeRole.EXECUTION],
    ) as postgres:
        yield postgres


@pytest.fixture
def claim_adapter(
    heartbeat_claim_pool,
):
    """Создаёт адаптер назначения исследований."""
    return create_claim_adapter(
        heartbeat_claim_pool,
    )


@pytest.fixture
def heartbeat_adapter(
    heartbeat_execution_pool,
):
    """Создаёт адаптер продления Worker Lease."""
    return create_heartbeat_adapter(
        heartbeat_execution_pool,
    )


@pytest_asyncio.fixture
async def claimed_research(
    heartbeat_database,
    claim_adapter,
):
    """Создаёт и назначает исследование через настоящий Claim."""
    _, connection, _ = heartbeat_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-01",
            max_n=1,
        ),
    )

    assert response.finalized
    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == run_id
    assert assignment.fence == 1
    assert assignment.attempt == 1

    return assignment


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_HEARTBEAT_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def test_heartbeat_extends_claimed_lease(
    claimed_research,
    heartbeat_adapter,
):
    """Продлевает Lease ранее назначенного исследования."""
    assignment = claimed_research

    request = HeartbeatBatchDTO(
        worker_id=assignment.worker_id,
        items=(
            HeartbeatItemDTO(
                run_id=assignment.run_id,
                tenant_id=assignment.tenant_id,
                fence=assignment.fence,
            ),
        ),
    )

    result = await heartbeat_adapter.heartbeat_batch(
        request=request,
    )

    assert result.extended_count == 1

    heartbeat = result.results[0]

    assert heartbeat.status == LeaseHeartbeatStatus.EXTENDED

    assert heartbeat.fence == assignment.fence

    assert heartbeat.lease_until is not None

    assert heartbeat.lease_until >= assignment.lease_until

    assert heartbeat.lease_until <= assignment.deadline_at


async def test_heartbeat_rejects_foreign_worker(
    claimed_research,
    heartbeat_adapter,
):
    """Не позволяет чужому Worker продлевать Lease."""
    assignment = claimed_research

    result = await heartbeat_adapter.heartbeat_batch(
        request=HeartbeatBatchDTO(
            worker_id="foreign-worker",
            items=(
                HeartbeatItemDTO(
                    run_id=assignment.run_id,
                    tenant_id=assignment.tenant_id,
                    fence=assignment.fence,
                ),
            ),
        ),
    )

    assert result.extended_count == 0

    assert result.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)


async def test_heartbeat_rejects_stale_fence(
    claimed_research,
    heartbeat_adapter,
):
    """Отклоняет несовпадающий fencing token."""
    assignment = claimed_research

    result = await heartbeat_adapter.heartbeat_batch(
        request=HeartbeatBatchDTO(
            worker_id=assignment.worker_id,
            items=(
                HeartbeatItemDTO(
                    run_id=assignment.run_id,
                    tenant_id=assignment.tenant_id,
                    fence=assignment.fence + 1,
                ),
            ),
        ),
    )

    assert result.extended_count == 0

    assert result.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)


async def test_heartbeat_rejects_foreign_tenant(
    claimed_research,
    heartbeat_adapter,
):
    """Не раскрывает исследование другого tenant."""
    assignment = claimed_research

    result = await heartbeat_adapter.heartbeat_batch(
        request=HeartbeatBatchDTO(
            worker_id=assignment.worker_id,
            items=(
                HeartbeatItemDTO(
                    run_id=assignment.run_id,
                    tenant_id=assignment.tenant_id + 1,
                    fence=assignment.fence,
                ),
            ),
        ),
    )

    assert result.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)


async def test_heartbeat_batch_handles_invalid_items(
    claimed_research,
    heartbeat_adapter,
):
    """Не отклоняет корректные Lease из-за чужих исследований."""
    assignment = claimed_research

    invalid_item = HeartbeatItemDTO(
        run_id=uuid4(),
        tenant_id=assignment.tenant_id,
        fence=1,
    )

    valid_item = HeartbeatItemDTO(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        fence=assignment.fence,
    )

    response = await heartbeat_adapter.heartbeat_batch(
        request=HeartbeatBatchDTO(
            worker_id=assignment.worker_id,
            items=(
                invalid_item,
                valid_item,
            ),
        ),
    )

    assert len(response.results) == 2

    assert response.extended_count == 1

    assert response.rejected_count == 1

    assert response.results[0].run_id == invalid_item.run_id

    assert response.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)

    assert response.results[1].run_id == valid_item.run_id

    assert response.results[1].status == (LeaseHeartbeatStatus.EXTENDED)


async def test_concurrent_heartbeat(
    claimed_research,
    heartbeat_adapter,
):
    """Безопасно обрабатывает конкурентное продление Lease."""
    assignment = claimed_research

    request = HeartbeatBatchDTO(
        worker_id=assignment.worker_id,
        items=(
            HeartbeatItemDTO(
                run_id=assignment.run_id,
                tenant_id=assignment.tenant_id,
                fence=assignment.fence,
            ),
        ),
    )

    first, second = await asyncio.gather(
        heartbeat_adapter.heartbeat_batch(
            request=request,
        ),
        heartbeat_adapter.heartbeat_batch(
            request=request,
        ),
    )

    assert first.extended_count == 1

    assert second.extended_count == 1

    assert first.results[0].fence == assignment.fence

    assert second.results[0].fence == assignment.fence


def build_heartbeat(
    assignment,
    *,
    worker_id=None,
    tenant_id=None,
    fence=None,
) -> HeartbeatBatchDTO:
    """Создаёт Heartbeat для назначенного исследования."""
    return HeartbeatBatchDTO(
        worker_id=(assignment.worker_id if worker_id is None else worker_id),
        items=(
            HeartbeatItemDTO(
                run_id=assignment.run_id,
                tenant_id=(assignment.tenant_id if tenant_id is None else tenant_id),
                fence=(assignment.fence if fence is None else fence),
            ),
        ),
    )


async def test_heartbeat_rejects_expired_lease(
    heartbeat_database,
    claimed_research,
    heartbeat_adapter,
):
    """Запрещает восстановление истёкшей Worker Lease."""
    _, connection, _ = heartbeat_database

    assignment = claimed_research

    await connection.execute(
        """
        UPDATE ai_run_leases
        SET
            heartbeat_at =
                statement_timestamp() - interval '120 seconds',

            lease_until =
                statement_timestamp() - interval '60 seconds'

        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    before = await connection.fetchrow(
        """
        SELECT heartbeat_at, lease_until
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    result = await heartbeat_adapter.heartbeat_batch(
        request=build_heartbeat(assignment),
    )

    assert result.extended_count == 0

    assert result.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)

    after = await connection.fetchrow(
        """
        SELECT heartbeat_at, lease_until
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    assert before == after


async def test_heartbeat_detects_cancellation(
    heartbeat_database,
    claimed_research,
    heartbeat_adapter,
):
    """Возвращает Worker признак запрошенной отмены."""
    _, connection, _ = heartbeat_database

    assignment = claimed_research

    await connection.execute(
        """
        UPDATE ai_research_runs
        SET
            cancel_requested = TRUE,
            cancel_requested_at = statement_timestamp()
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    result = await heartbeat_adapter.heartbeat_batch(
        request=build_heartbeat(assignment),
    )

    assert result.extended_count == 0

    assert result.results[0].status == (LeaseHeartbeatStatus.CANCEL_REQUESTED)

    lease_until = await connection.fetchval(
        """
        SELECT lease_until
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    assert lease_until == assignment.lease_until


async def test_heartbeat_rejects_missing_lease(
    heartbeat_database,
    claimed_research,
    heartbeat_adapter,
):
    """Не создаёт отсутствующую Worker Lease."""
    _, connection, _ = heartbeat_database

    assignment = claimed_research

    await connection.execute(
        """
        DELETE FROM ai_run_leases
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    result = await heartbeat_adapter.heartbeat_batch(
        request=build_heartbeat(assignment),
    )

    assert result.extended_count == 0

    assert result.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)

    count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    assert count == 0


async def test_heartbeat_preserves_research_state(
    heartbeat_database,
    claimed_research,
    heartbeat_adapter,
):
    """Не изменяет attempt, fence и состояние исследования."""
    _, connection, _ = heartbeat_database

    assignment = claimed_research

    query = """
        SELECT *
        FROM ai_research_runs
        WHERE run_id = $1
    """

    before = await connection.fetchrow(
        query,
        assignment.run_id,
    )

    result = await heartbeat_adapter.heartbeat_batch(
        request=build_heartbeat(assignment),
    )

    assert result.extended_count == 1

    after = await connection.fetchrow(
        query,
        assignment.run_id,
    )

    assert before == after


async def test_heartbeat_preserves_capacity(
    heartbeat_database,
    claimed_research,
    heartbeat_adapter,
):
    """Не изменяет счётчики Capacity и virtual runtime."""
    _, connection, _ = heartbeat_database

    assignment = claimed_research

    tenant_query = """
        SELECT *
        FROM ai_tenant_capacity
        WHERE tenant_id = $1
    """

    shard_query = """
        SELECT *
        FROM ai_capacity_shard
        ORDER BY shard_id
    """

    tenant_before = await connection.fetchrow(
        tenant_query,
        assignment.tenant_id,
    )

    shards_before = await connection.fetch(shard_query)

    result = await heartbeat_adapter.heartbeat_batch(
        request=build_heartbeat(assignment),
    )

    assert result.extended_count == 1

    tenant_after = await connection.fetchrow(
        tenant_query,
        assignment.tenant_id,
    )

    shards_after = await connection.fetch(shard_query)

    assert tenant_before == tenant_after
    assert shards_before == shards_after


async def test_heartbeat_does_not_append_events(
    heartbeat_database,
    claimed_research,
    heartbeat_adapter,
):
    """Не засоряет durable event journal heartbeat-событиями."""
    _, connection, _ = heartbeat_database

    assignment = claimed_research

    query = """
        SELECT COUNT(*)
        FROM ai_run_events
        WHERE run_id = $1
    """

    before = await connection.fetchval(
        query,
        assignment.run_id,
    )

    for _ in range(3):
        result = await heartbeat_adapter.heartbeat_batch(
            request=build_heartbeat(assignment),
        )

        assert result.extended_count == 1

    after = await connection.fetchval(
        query,
        assignment.run_id,
    )

    assert before == after


async def test_heartbeat_handles_multiple_tenants(
    heartbeat_database,
    claim_adapter,
    heartbeat_adapter,
):
    """Продлевает Lease нескольких tenant одного Worker."""
    _, connection, _ = heartbeat_database

    assignments = []

    for tenant_id in (125, 126, 127):
        run_id = await seed_tenant(
            connection,
            tenant_id=tenant_id,
        )

        response = await execute_claim(
            claim_adapter,
            build_claim(
                worker_id="worker-01",
                max_n=1,
            ),
        )

        assert len(response.assignments) == 1

        assignment = response.assignments[0]

        assert assignment.run_id == run_id

        assignments.append(assignment)

    # Обратный порядок проверяет сохранение порядка ответа.
    assignments.reverse()

    request = HeartbeatBatchDTO(
        worker_id="worker-01",
        items=tuple(
            HeartbeatItemDTO(
                run_id=assignment.run_id,
                tenant_id=assignment.tenant_id,
                fence=assignment.fence,
            )
            for assignment in assignments
        ),
    )

    result = await heartbeat_adapter.heartbeat_batch(
        request=request,
    )

    assert result.extended_count == 3
    assert result.rejected_count == 0

    assert tuple(item.run_id for item in result.results) == tuple(
        item.run_id for item in request.items
    )


async def test_heartbeat_context_does_not_leak(
    claimed_research,
    heartbeat_adapter,
    heartbeat_execution_pool,
):
    """Не сохраняет tenant и Worker context после транзакции."""
    result = await heartbeat_adapter.heartbeat_batch(
        request=build_heartbeat(claimed_research),
    )

    assert result.extended_count == 1

    async with heartbeat_execution_pool.session_factory() as session:
        row = await session.execute(
            select(
                func.current_setting(
                    "app.tenant_id",
                    True,
                ),
                func.current_setting(
                    "app.worker_id",
                    True,
                ),
            )
        )

        tenant_id, worker_id = row.one()

        assert tenant_id in (None, "")
        assert worker_id in (None, "")
