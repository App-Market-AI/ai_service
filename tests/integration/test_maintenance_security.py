from datetime import timedelta

import pytest
from sqlalchemy import (
    func,
    select,
    table,
    update,
)
from sqlalchemy.dialects.postgresql import asyncpg
from sqlalchemy.exc import DBAPIError

from src.infrastructure.postgres.models.ai_capacity_shard import (
    AiCapacityShard,
)
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.models.ai_tenant_capacity import (
    AiTenantCapacity,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.finalization import (
    read_research_state,
)
from tests.integration import (
    test_transactional_maintenance as fixtures,
)
from tests.integration.test_scheduler_repository import insert_run
from tests.integration.test_transactional_cancellation import (
    open_runtime_session_factory,
)

maintenance_database = fixtures.maintenance_database

accepted_run = fixtures.accepted_run

maintenance_adapter = fixtures.maintenance_adapter

mark_cancel_requested = fixtures.mark_cancel_requested


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


async def apply_cancelled_transition(
    session,
    *,
    run_id,
):
    """Выполняет терминальный переход без освобождения Capacity."""
    now = await session.scalar(
        select(func.clock_timestamp()),
    )

    assert now is not None

    statement = (
        update(AiResearchRun)
        .where(
            AiResearchRun.run_id == run_id,
        )
        .values(
            status="cancelled",
            result_kind=None,
            error_code=None,
            finished_at=now,
            expires_at=now + timedelta(days=30),
            event_seq=AiResearchRun.event_seq + 1,
        )
        .returning(
            AiResearchRun.run_id,
        )
        .execution_options(
            synchronize_session=False,
        )
    )

    updated = await session.scalar(
        statement,
    )

    assert updated == run_id


async def seed_additional_research(
    connection,
    *,
    tenant_id: int,
):
    """Создаёт дополнительное исследование существующего Tenant."""
    async with connection.transaction():
        tenant_statement = (
            update(AiTenantCapacity)
            .where(
                AiTenantCapacity.tenant_id == tenant_id,
            )
            .values(
                pending_runs=AiTenantCapacity.pending_runs + 1,
            )
            .returning(
                AiTenantCapacity.shard_id,
            )
        )

        tenant_compiled = tenant_statement.compile(
            dialect=asyncpg.dialect(),
            compile_kwargs={
                "render_postcompile": True,
            },
        )

        shard_id = await connection.fetchval(
            str(tenant_compiled),
            *(
                tenant_compiled.params[name]
                for name in tenant_compiled.positiontup or ()
            ),
        )

        assert shard_id is not None

        shard_statement = (
            update(AiCapacityShard)
            .where(
                AiCapacityShard.shard_id == shard_id,
            )
            .values(
                pending_runs=AiCapacityShard.pending_runs + 1,
            )
        )

        shard_compiled = shard_statement.compile(
            dialect=asyncpg.dialect(),
            compile_kwargs={
                "render_postcompile": True,
            },
        )

        await connection.execute(
            str(shard_compiled),
            *(shard_compiled.params[name] for name in shard_compiled.positiontup or ()),
        )

        return await insert_run(
            connection,
            tenant_id=tenant_id,
            user_id=408,
        )


async def test_partial_maintenance_cannot_commit(
    maintenance_database,
    accepted_run,
):
    """Запрещает commit неполной терминальной транзакции."""
    database, connection, password = maintenance_database

    await mark_cancel_requested(
        connection,
        run_id=accepted_run,
    )

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        factory() as session,
    ):
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await apply_cancelled_transition(
                    session,
                    run_id=accepted_run,
                )

    assert captured.value.orig.sqlstate == "42501"

    assert "Incomplete maintenance finalization transaction" in str(captured.value)

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert before == after


async def test_maintenance_cannot_finalize_eligible_research(
    maintenance_database,
    accepted_run,
):
    """Запрещает отменять исследование без запроса пользователя."""
    database, connection, password = maintenance_database

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        factory() as session,
    ):
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await apply_cancelled_transition(
                    session,
                    run_id=accepted_run,
                )

    assert captured.value.orig.sqlstate == "42501"

    assert "Accepted research is not eligible for maintenance" in str(captured.value)

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert before == after


@pytest.mark.parametrize(
    "scope",
    [
        "tenant",
        "shard",
    ],
)
async def test_maintenance_cannot_release_unrelated_capacity(
    maintenance_database,
    accepted_run,
    scope,
):
    """Запрещает освобождение Capacity без терминального перехода."""
    database, connection, password = maintenance_database

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    if scope == "tenant":
        statement = (
            update(AiTenantCapacity)
            .where(
                AiTenantCapacity.tenant_id == before["run"]["tenant_id"],
            )
            .values(
                pending_runs=(AiTenantCapacity.pending_runs - 1),
            )
        )

    else:
        statement = (
            update(AiCapacityShard)
            .where(
                AiCapacityShard.shard_id == before["tenant"]["shard_id"],
            )
            .values(
                pending_runs=(AiCapacityShard.pending_runs - 1),
            )
        )

    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        factory() as session,
    ):
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await session.execute(
                    statement.execution_options(
                        synchronize_session=False,
                    ),
                )

    assert captured.value.orig.sqlstate == "42501"

    assert f"Missing or duplicate maintenance {scope} capacity release" in str(
        captured.value
    )

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert before == after


async def test_maintenance_guard_has_no_direct_access(
    maintenance_database,
):
    """Запрещает непосредственное чтение служебного Guard."""
    database, _, password = maintenance_database

    guard = table(
        "ai_maintenance_guard",
        schema="public",
    )

    statement = select(func.count()).select_from(guard)

    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        factory() as session,
    ):
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await session.execute(
                    statement,
                )

    assert captured.value.orig.sqlstate == "42501"


async def test_maintenance_guard_accepts_complete_transaction(
    maintenance_database,
    maintenance_adapter,
    accepted_run,
):
    """Разрешает полную атомарную финализацию через адаптер."""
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
    assert after["run"]["result_kind"] is None
    assert after["run"]["error_code"] is None

    assert after["result"] is not None
    assert after["result"]["answer"] is None
    assert after["lease"] is None

    assert after["tenant"]["pending_runs"] == before["tenant"]["pending_runs"] - 1

    assert after["shard"]["pending_runs"] == before["shard"]["pending_runs"] - 1

    assert after["tenant"]["active_runs"] == before["tenant"]["active_runs"]

    assert after["shard"]["active_runs"] == before["shard"]["active_runs"]

    assert after["run"]["event_seq"] == before["run"]["event_seq"] + 1

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1

    terminal_event = terminal_events[0]

    assert terminal_event["seq"] == after["run"]["event_seq"]


@pytest.mark.parametrize(
    "scope",
    [
        "tenant",
        "shard",
    ],
)
async def test_maintenance_cannot_release_capacity_twice(
    maintenance_database,
    accepted_run,
    scope,
):
    """Запрещает повторное освобождение Capacity другого исследования."""
    database, connection, password = maintenance_database

    await mark_cancel_requested(
        connection,
        run_id=accepted_run,
    )

    first_state = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    tenant_id = first_state["run"]["tenant_id"]

    second_run_id = await seed_additional_research(
        connection,
        tenant_id=tenant_id,
    )

    first_before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    second_before = await read_research_state(
        connection,
        run_id=second_run_id,
    )

    assert first_before["tenant"]["pending_runs"] == 2
    assert first_before["shard"]["pending_runs"] == 2

    tenant_release = (
        update(AiTenantCapacity)
        .where(
            AiTenantCapacity.tenant_id == tenant_id,
            AiTenantCapacity.pending_runs > 0,
        )
        .values(
            pending_runs=AiTenantCapacity.pending_runs - 1,
        )
        .returning(
            AiTenantCapacity.pending_runs,
        )
        .execution_options(
            synchronize_session=False,
        )
    )

    shard_release = (
        update(AiCapacityShard)
        .where(
            AiCapacityShard.shard_id == first_before["tenant"]["shard_id"],
            AiCapacityShard.pending_runs > 0,
        )
        .values(
            pending_runs=AiCapacityShard.pending_runs - 1,
        )
        .returning(
            AiCapacityShard.pending_runs,
        )
        .execution_options(
            synchronize_session=False,
        )
    )

    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        factory() as session,
    ):
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await apply_cancelled_transition(
                    session,
                    run_id=accepted_run,
                )

                remaining = await session.scalar(
                    tenant_release,
                )

                assert remaining == 1

                if scope == "tenant":
                    await session.scalar(
                        tenant_release,
                    )

                else:
                    remaining = await session.scalar(
                        shard_release,
                    )

                    assert remaining == 1

                    await session.scalar(
                        shard_release,
                    )

    assert captured.value.orig.sqlstate == "42501"

    assert f"Missing or duplicate maintenance {scope} capacity release" in str(
        captured.value
    )

    first_after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    second_after = await read_research_state(
        connection,
        run_id=second_run_id,
    )

    assert first_after == first_before
    assert second_after == second_before

    assert first_after["tenant"]["pending_runs"] == 2
    assert first_after["shard"]["pending_runs"] == 2
