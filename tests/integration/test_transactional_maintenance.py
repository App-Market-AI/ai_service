import asyncio
from secrets import token_hex

import pytest
import pytest_asyncio
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import asyncpg

from src.infrastructure.postgres.adapters.transactional_maintenance import (
    TransactionalMaintenanceAdapter,
)
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import set_role_password
from tests.helpers.finalization import (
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

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]

TENANT_ID = 125


def assert_running_research_finalized(
    *,
    before,
    after,
    expected_status: str,
    expected_error_code: str | None,
):
    """Проверяет инварианты завершения RUNNING-исследования."""
    assert before["run"]["status"] == "running"

    assert before["lease"] is not None

    assert after["run"]["status"] == expected_status

    assert after["run"]["error_code"] == expected_error_code

    assert after["run"]["finished_at"] is not None

    assert after["run"]["result_kind"] is None

    assert after["run"]["attempt"] == before["run"]["attempt"]

    assert after["run"]["fence"] == before["run"]["fence"]

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["result"]["answer"] is None

    assert after["run"]["event_seq"] == before["run"]["event_seq"] + 1

    for scope in ("tenant", "shard"):
        assert after[scope]["active_runs"] == before[scope]["active_runs"] - 1

        assert after[scope]["pending_runs"] == before[scope]["pending_runs"]

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1

    assert terminal_events[0]["seq"] == after["run"]["event_seq"]


@pytest_asyncio.fixture
async def maintenance_database(
    migration_database,
):
    """Подготавливает защищённую PostgreSQL для Maintenance."""
    async with prepare_finalization_database(
        migration_database,
    ) as (
        connection,
        _,
        _,
    ):
        # Устанавливаем защиту терминальных переходов
        # и атомарности Maintenance.
        await configure_maintenance_security(
            connection,
        )

        password = token_hex(32)

        await set_role_password(
            connection,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        )

        try:
            yield (
                migration_database,
                connection,
                password,
            )

        finally:
            await set_role_password(
                connection,
                role=PostgresRuntimeRole.MAINTENANCE,
                password=None,
            )


@pytest_asyncio.fixture
async def maintenance_adapter(
    maintenance_database,
):
    """Создаёт адаптер под настоящей Maintenance Role."""
    database, _, password = maintenance_database

    async with open_runtime_session_factory(
        database=database,
        role=PostgresRuntimeRole.MAINTENANCE,
        password=password,
    ) as factory:
        yield TransactionalMaintenanceAdapter(
            session_factory=factory,
            max_attempts=3,
            retention_days=30,
        )


@pytest_asyncio.fixture
async def accepted_run(
    maintenance_database,
):
    """Создаёт ожидающее исследование для Sweeper."""
    _, connection, _ = maintenance_database

    return await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )


async def mark_cancel_requested(
    connection,
    *,
    run_id,
):
    """Подготавливает исследование с запрошенной отменой."""
    statement = (
        update(AiResearchRun)
        .where(
            AiResearchRun.run_id == run_id,
        )
        .values(
            cancel_requested=True,
            cancel_requested_at=func.clock_timestamp(),
        )
    )

    compiled = statement.compile(
        dialect=asyncpg.dialect(),
        compile_kwargs={
            "render_postcompile": True,
        },
    )

    await connection.execute(
        str(compiled),
        *(compiled.params[name] for name in compiled.positiontup or ()),
    )


async def test_sweep_cancelled_accepted(
    maintenance_database,
    maintenance_adapter,
    accepted_run,
):
    """Завершает ожидающее исследование и освобождает Pending Capacity."""
    _, connection, _ = maintenance_database

    await mark_cancel_requested(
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
    assert result.cancelled == 1
    assert result.finalized == 1

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert after["run"]["status"] == "cancelled"
    assert after["run"]["finished_at"] is not None
    assert after["run"]["error_code"] is None
    assert after["run"]["result_kind"] is None

    assert after["lease"] is None

    assert after["result"] is not None
    assert after["result"]["answer"] is None

    for scope in ("tenant", "shard"):
        assert after[scope]["pending_runs"] == before[scope]["pending_runs"] - 1

        assert after[scope]["active_runs"] == before[scope]["active_runs"]

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1


async def test_sweeper_is_idempotent(
    maintenance_database,
    maintenance_adapter,
    accepted_run,
):
    """Не выполняет повторную финализацию исследования."""
    _, connection, _ = maintenance_database

    await mark_cancel_requested(
        connection,
        run_id=accepted_run,
    )

    first_result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert first_result.finalized == 1

    first_state = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    second_result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert second_result.finalized == 0

    second_state = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert first_state == second_state


async def test_concurrent_sweepers(
    maintenance_database,
    maintenance_adapter,
    accepted_run,
):
    """Не допускает повторного освобождения Capacity."""
    _, connection, _ = maintenance_database

    await mark_cancel_requested(
        connection,
        run_id=accepted_run,
    )

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    async with asyncio.timeout(10):
        results = await asyncio.gather(
            *(
                maintenance_adapter.sweep(
                    batch_size=10,
                )
                for _ in range(5)
            ),
        )

    assert sum(result.finalized for result in results) == 1

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert after["run"]["status"] == "cancelled"
    assert after["result"] is not None
    assert after["lease"] is None

    assert after["tenant"]["pending_runs"] == before["tenant"]["pending_runs"] - 1

    assert after["shard"]["pending_runs"] == before["shard"]["pending_runs"] - 1

    assert after["tenant"]["active_runs"] == before["tenant"]["active_runs"]

    assert after["shard"]["active_runs"] == before["shard"]["active_runs"]

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1


async def test_sweeper_preserves_accepted_research(
    maintenance_database,
    maintenance_adapter,
    accepted_run,
):
    """Не изменяет исследование, которое ожидает выполнения."""
    _, connection, _ = maintenance_database

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    result = await maintenance_adapter.sweep(
        batch_size=10,
    )

    assert result.finalized == 0

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert before == after
