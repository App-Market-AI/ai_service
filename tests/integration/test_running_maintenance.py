import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
from secrets import token_hex
from typing import Any
from uuid import UUID

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import asyncpg as asyncpg_dialect

from src.domain.research.finalization import FinalizationStatus
from src.infrastructure.postgres.adapters.transactional_finalization import (
    TransactionalFinalizationAdapter,
)
from src.infrastructure.postgres.adapters.transactional_maintenance import (
    TransactionalMaintenanceAdapter,
)
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.runtime_role import PostgresRuntimeRole
from tests.helpers.execution import (
    build_claim,
    create_claim_adapter,
    execute_claim,
    open_execution_pool,
    set_role_password,
)
from tests.helpers.finalization import (
    build_complete,
    open_finalization_session_factory,
    prepare_finalization_database,
    read_research_state,
)
from tests.helpers.postgres_security import (
    configure_maintenance_security,
)
from tests.integration.test_scheduler_repository import seed_tenant
from tests.integration.test_transactional_cancellation import (
    open_runtime_session_factory,
)
from tests.integration.test_transactional_maintenance import (
    assert_running_research_finalized,
    mark_cancel_requested,
)
from tests.integration.test_transactional_reclaim import expire_lease

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


TENANT_ID = 125

WORKER_ID = "worker-01"

SECOND_WORKER_ID = "worker-02"


# ============================================================
# Fixtures
# ============================================================


@pytest_asyncio.fixture
async def running_database(
    migration_database: str,
) -> AsyncIterator[
    tuple[
        str,
        asyncpg.Connection,
        str,
        str,
        str,
    ]
]:
    """Подготавливает PostgreSQL с защищёнными runtime-ролями."""
    async with prepare_finalization_database(
        migration_database,
    ) as (
        connection,
        claim_password,
        finalization_password,
    ):
        await configure_maintenance_security(
            connection,
        )

        maintenance_password = token_hex(32)

        await set_role_password(
            connection,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=maintenance_password,
        )

        try:
            yield (
                migration_database,
                connection,
                claim_password,
                finalization_password,
                maintenance_password,
            )

        finally:
            await set_role_password(
                connection,
                role=PostgresRuntimeRole.MAINTENANCE,
                password=None,
            )


@pytest_asyncio.fixture
async def claim_adapter(
    running_database,
):
    """Создаёт настоящий адаптер Claim."""
    database, _, claim_password, _, _ = running_database

    async with open_execution_pool(
        database=database,
        role=PostgresRuntimeRole.CLAIM,
        password=claim_password,
    ) as postgres:
        yield create_claim_adapter(
            postgres,
        )


@pytest_asyncio.fixture
async def maintenance_adapter(
    running_database,
):
    """Создаёт защищённый Maintenance Adapter."""
    database, _, _, _, maintenance_password = running_database

    async with open_runtime_session_factory(
        database=database,
        role=PostgresRuntimeRole.MAINTENANCE,
        password=maintenance_password,
    ) as factory:
        yield TransactionalMaintenanceAdapter(
            session_factory=factory,
            max_attempts=3,
            retention_days=30,
        )


@pytest_asyncio.fixture
async def finalization_adapter(
    running_database,
):
    """Создаёт настоящий адаптер Worker Finalization."""
    database, _, _, finalization_password, _ = running_database

    async with open_finalization_session_factory(
        database=database,
        password=finalization_password,
    ) as factory:
        yield TransactionalFinalizationAdapter(
            session_factory=factory,
            statement_timeout_ms=5000,
            lock_timeout_ms=2000,
        )


@pytest_asyncio.fixture
async def accepted_run(
    running_database,
):
    """Создаёт ожидающее исследование."""
    _, connection, _, _, _ = running_database

    return await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )


@pytest_asyncio.fixture
async def claimed_research(
    accepted_run,
    claim_adapter,
):
    """Назначает исследование настоящему Worker."""
    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id=WORKER_ID,
            max_n=1,
        ),
    )

    assert response.finalized
    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == accepted_run
    assert assignment.worker_id == WORKER_ID
    assert assignment.attempt == 1
    assert assignment.fence == 1

    return assignment


@pytest_asyncio.fixture
async def exhausted_research(
    running_database,
    claimed_research,
    claim_adapter,
):
    """Исчерпывает все разрешённые попытки выполнения."""
    _, connection, _, _, _ = running_database

    assignment = claimed_research

    for expected_attempt in (2, 3):
        await expire_lease(
            connection,
            assignment.run_id,
        )

        response = await execute_claim(
            claim_adapter,
            build_claim(
                worker_id=f"worker-attempt-{expected_attempt}",
                max_n=1,
            ),
        )

        assert response.finalized
        assert len(response.assignments) == 1

        previous = assignment

        assignment = response.assignments[0]

        assert assignment.run_id == previous.run_id
        assert assignment.attempt == expected_attempt
        assert assignment.fence == previous.fence + 1

    await expire_lease(
        connection,
        assignment.run_id,
    )

    assert assignment.attempt == 3
    assert assignment.fence == 3

    return assignment


# ============================================================
# Helpers
# ============================================================


async def update_test_run(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
    values: dict[str, Any],
) -> None:
    """Изменяет тестовое состояние через административное подключение."""
    statement = (
        update(AiResearchRun)
        .where(
            AiResearchRun.run_id == run_id,
        )
        .values(
            **values,
        )
    )

    compiled = statement.compile(
        dialect=asyncpg_dialect.dialect(),
        compile_kwargs={
            "render_postcompile": True,
        },
    )

    result = await connection.execute(
        str(compiled),
        *(compiled.params[name] for name in compiled.positiontup or ()),
    )

    assert result == "UPDATE 1"


async def expire_deadline(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
) -> None:
    """Устанавливает истёкший Deadline без нарушения временных ограничений."""
    state = await read_research_state(
        connection,
        run_id=run_id,
    )

    created_at = state["run"]["created_at"]

    deadline_at = created_at + timedelta(
        microseconds=1,
    )

    database_now = await connection.fetchval(
        "SELECT clock_timestamp()",
    )

    assert database_now is not None
    assert deadline_at < database_now

    await update_test_run(
        connection,
        run_id=run_id,
        values={
            "deadline_at": deadline_at,
        },
    )


async def set_unsettled_accounting(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
    field: str,
    value: Decimal | int,
) -> None:
    """Имитирует незавершённый учёт ресурсов исследования."""
    await update_test_run(
        connection,
        run_id=run_id,
        values={
            field: value,
        },
    )


# ============================================================
# Running research lifecycle
# ============================================================


async def test_sweeper_preserves_active_running_research(
    running_database,
    maintenance_adapter,
    claimed_research,
):
    """Не изменяет RUNNING-исследование с действующим Lease."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["status"] == "running"
    assert before["lease"] is not None

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.finalized == 0

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


async def test_sweeper_preserves_cancelled_running_with_active_lease(
    running_database,
    maintenance_adapter,
    claimed_research,
):
    """Ожидает истечения Lease после запроса отмены."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await mark_cancel_requested(
        connection,
        run_id=run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["cancel_requested"] is True

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.finalized == 0

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


async def test_sweeper_finalizes_cancelled_running(
    running_database,
    maintenance_adapter,
    claimed_research,
):
    """Завершает отменённое RUNNING-исследование после истечения Lease."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await mark_cancel_requested(
        connection,
        run_id=run_id,
    )

    await expire_lease(
        connection,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.scanned == 1
    assert result.cancelled == 1
    assert result.finalized == 1

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert_running_research_finalized(
        before=before,
        after=after,
        expected_status="cancelled",
        expected_error_code=None,
    )

    assert after["run"]["cancel_requested"] is True


async def test_sweeper_preserves_reclaimable_research(
    running_database,
    maintenance_adapter,
    claimed_research,
):
    """Сохраняет исследование, доступное для повторного Claim."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await expire_lease(
        connection,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["attempt"] == 1

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.finalized == 0

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


async def test_sweeper_finalizes_exhausted_research(
    running_database,
    maintenance_adapter,
    exhausted_research,
):
    """Завершает исследование после исчерпания попыток."""
    _, connection, _, _, _ = running_database

    run_id = exhausted_research.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["attempt"] == 3
    assert before["run"]["fence"] == 3

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.scanned == 1
    assert result.worker_lost == 1
    assert result.finalized == 1

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert_running_research_finalized(
        before=before,
        after=after,
        expected_status="failed",
        expected_error_code="worker_lost",
    )


# ============================================================
# Deadline
# ============================================================


async def test_sweeper_finalizes_expired_running_deadline(
    running_database,
    maintenance_adapter,
    claimed_research,
):
    """Завершает RUNNING по Deadline даже при действующем Lease."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await expire_deadline(
        connection,
        run_id=run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    database_now = await connection.fetchval(
        "SELECT clock_timestamp()",
    )

    assert before["lease"]["lease_until"] > database_now

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.scanned == 1
    assert result.deadline_exceeded == 1
    assert result.finalized == 1

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert_running_research_finalized(
        before=before,
        after=after,
        expected_status="failed",
        expected_error_code="deadline_exceeded",
    )


async def test_sweeper_finalizes_expired_accepted_deadline(
    running_database,
    maintenance_adapter,
    accepted_run,
):
    """Завершает ACCEPTED по Deadline и освобождает Pending Capacity."""
    _, connection, _, _, _ = running_database

    await expire_deadline(
        connection,
        run_id=accepted_run,
    )

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.scanned == 1
    assert result.deadline_exceeded == 1
    assert result.finalized == 1

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert after["run"]["status"] == "failed"
    assert after["run"]["error_code"] == "deadline_exceeded"

    assert after["run"]["finished_at"] is not None
    assert after["run"]["result_kind"] is None

    assert after["lease"] is None

    assert after["result"] is not None
    assert after["result"]["answer"] is None

    for scope in ("tenant", "shard"):
        assert after[scope]["pending_runs"] == before[scope]["pending_runs"] - 1

        assert after[scope]["active_runs"] == before[scope]["active_runs"]

    assert after["run"]["event_seq"] == before["run"]["event_seq"] + 1

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1


# ============================================================
# Accounting protection
# ============================================================


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("budget_reserved_usd", Decimal("0.01")),
        ("budget_unknown_usd", Decimal("0.01")),
        ("tokens_reserved", 100),
        ("tokens_unknown", 100),
        ("llm_calls_reserved", 1),
        ("llm_calls_unknown", 1),
    ],
)
async def test_sweeper_preserves_unsettled_accounting(
    running_database,
    maintenance_adapter,
    claimed_research,
    field,
    value,
):
    """Запрещает завершение при незавершённом учёте ресурсов."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await expire_deadline(
        connection,
        run_id=run_id,
    )

    await set_unsettled_accounting(
        connection,
        run_id=run_id,
        field=field,
        value=value,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"][field] == value

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.finalized == 0

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


# ============================================================
# Concurrent maintenance
# ============================================================


async def test_concurrent_sweepers_finalize_running_once(
    running_database,
    maintenance_adapter,
    claimed_research,
):
    """Гарантирует единственную финализацию RUNNING-исследования."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await mark_cancel_requested(
        connection,
        run_id=run_id,
    )

    await expire_lease(
        connection,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.timeout(15):
        results = await asyncio.gather(
            *(
                maintenance_adapter.sweep(
                    batch_size=10,
                )
                for _ in range(5)
            ),
        )

    assert sum(result.finalized for result in results) == 1

    assert sum(result.cancelled for result in results) == 1

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert_running_research_finalized(
        before=before,
        after=after,
        expected_status="cancelled",
        expected_error_code=None,
    )


# ============================================================
# Maintenance / Reclaim concurrency
# ============================================================


async def test_maintenance_and_reclaim_cancelled_research(
    running_database,
    maintenance_adapter,
    claim_adapter,
    claimed_research,
):
    """Не позволяет повторно назначить отменённое исследование."""
    _, connection, _, _, _ = running_database

    run_id = claimed_research.run_id

    await mark_cancel_requested(
        connection,
        run_id=run_id,
    )

    await expire_lease(
        connection,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.timeout(15):
        maintenance_result, claim_result = await asyncio.gather(
            maintenance_adapter.sweep(
                batch_size=10,
            ),
            execute_claim(
                claim_adapter,
                build_claim(
                    worker_id=SECOND_WORKER_ID,
                    max_n=1,
                ),
            ),
        )

    assert maintenance_result.finalized == 1
    assert maintenance_result.cancelled == 1

    assert claim_result.finalized
    assert len(claim_result.assignments) == 0

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert_running_research_finalized(
        before=before,
        after=after,
        expected_status="cancelled",
        expected_error_code=None,
    )

    assert after["run"]["fence"] == claimed_research.fence


# ============================================================
# Maintenance / Finalization concurrency
# ============================================================


async def test_maintenance_and_finalization_expired_deadline(
    running_database,
    maintenance_adapter,
    finalization_adapter,
    claimed_research,
):
    """Не позволяет Worker успешно завершить просроченное исследование."""
    _, connection, _, _, _ = running_database

    assignment = claimed_research

    await expire_deadline(
        connection,
        run_id=assignment.run_id,
    )

    before = await read_research_state(
        connection,
        run_id=assignment.run_id,
    )

    request = build_complete(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        worker_id=assignment.worker_id,
        fence=assignment.fence,
    )

    async with asyncio.timeout(15):
        maintenance_result, finalization_result = await asyncio.gather(
            maintenance_adapter.sweep(
                batch_size=10,
            ),
            finalization_adapter.complete(
                request=request,
            ),
        )

    assert maintenance_result.finalized == 1
    assert maintenance_result.deadline_exceeded == 1

    assert finalization_result.status in {
        FinalizationStatus.DEADLINE_EXCEEDED,
        FinalizationStatus.LEASE_LOST,
    }

    after = await read_research_state(
        connection,
        run_id=assignment.run_id,
    )

    assert_running_research_finalized(
        before=before,
        after=after,
        expected_status="failed",
        expected_error_code="deadline_exceeded",
    )


async def test_worker_cannot_finalize_after_maintenance(
    running_database,
    maintenance_adapter,
    finalization_adapter,
    claimed_research,
):
    """Отклоняет позднюю финализацию Worker после Maintenance."""
    _, connection, _, _, _ = running_database

    assignment = claimed_research

    await mark_cancel_requested(
        connection,
        run_id=assignment.run_id,
    )

    await expire_lease(
        connection,
        assignment.run_id,
    )

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.cancelled == 1
    assert result.finalized == 1

    before = await read_research_state(
        connection,
        run_id=assignment.run_id,
    )

    request = build_complete(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        worker_id=assignment.worker_id,
        fence=assignment.fence,
    )

    finalization_result = await finalization_adapter.complete(
        request=request,
    )

    assert finalization_result.status == FinalizationStatus.LEASE_LOST

    after = await read_research_state(
        connection,
        run_id=assignment.run_id,
    )

    assert after == before
