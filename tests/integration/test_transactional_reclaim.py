import asyncio
import os

import pytest
import pytest_asyncio
from sqlalchemy import String, cast, func, select, text
from sqlalchemy.exc import DBAPIError

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatItemDTO,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)
from src.infrastructure.postgres.catalog import PG_TRIGGER
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
    PostgresRuntimeRoleError,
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

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_RECLAIM_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def bind_worker_context(
    session,
    worker_id: str,
):
    """Устанавливает тестовый контекст Worker."""
    await session.execute(
        select(
            func.set_config(
                "app.worker_id",
                worker_id,
                True,
            )
        )
    )


@pytest_asyncio.fixture
async def reclaim_database(migration_database):
    """Подготавливает защищённую базу Reclaim."""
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
async def reclaim_claim_pool(reclaim_database):
    """Создаёт PostgreSQL Pool для Claim и Reclaim."""
    database, _, passwords = reclaim_database

    async with open_execution_pool(
        database=database,
        role=PostgresRuntimeRole.CLAIM,
        password=passwords[PostgresRuntimeRole.CLAIM],
    ) as postgres:
        yield postgres


@pytest_asyncio.fixture
async def reclaim_execution_pool(reclaim_database):
    """Создаёт PostgreSQL Pool для проверки старого Worker."""
    database, _, passwords = reclaim_database

    async with open_execution_pool(
        database=database,
        role=PostgresRuntimeRole.EXECUTION,
        password=passwords[PostgresRuntimeRole.EXECUTION],
    ) as postgres:
        yield postgres


@pytest.fixture
def claim_adapter(reclaim_claim_pool):
    """Создаёт транзакционный адаптер Claim."""
    return create_claim_adapter(reclaim_claim_pool)


@pytest.fixture
def heartbeat_adapter(reclaim_execution_pool):
    """Создаёт транзакционный адаптер Heartbeat."""
    return create_heartbeat_adapter(
        reclaim_execution_pool,
    )


async def expire_lease(
    connection,
    run_id,
):
    """Имитирует потерю Worker после назначения исследования."""
    await connection.execute(
        """
        UPDATE ai_run_leases
        SET
            heartbeat_at =
                clock_timestamp() - interval '120 seconds',

            lease_until =
                clock_timestamp() - interval '60 seconds'

        WHERE run_id = $1
        """,
        run_id,
    )


@pytest_asyncio.fixture
async def expired_assignment(
    reclaim_database,
    claim_adapter,
):
    """Создаёт исследование с истёкшей Worker Lease."""
    _, connection, _ = reclaim_database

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

    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == run_id

    await expire_lease(
        connection,
        run_id,
    )

    return assignment


@pytest_asyncio.fixture
async def exhausted_assignment(
    reclaim_database,
    expired_assignment,
    claim_adapter,
):
    """Создаёт исследование с исчерпанными попытками выполнения."""
    _, connection, _ = reclaim_database

    assignment = expired_assignment

    assert assignment.attempt == 1
    assert assignment.fence == 1

    for attempt in (2, 3):
        response = await execute_claim(
            claim_adapter,
            build_claim(
                worker_id=f"worker-attempt-{attempt}",
                max_n=1,
            ),
        )

        assert response.finalized
        assert len(response.assignments) == 1

        previous = assignment
        assignment = response.assignments[0]

        assert assignment.run_id == previous.run_id
        assert assignment.attempt == previous.attempt + 1
        assert assignment.fence == previous.fence + 1

        await expire_lease(
            connection,
            assignment.run_id,
        )

    assert assignment.attempt == 3
    assert assignment.fence == 3

    return assignment


async def test_reclaim_expired_running(
    expired_assignment,
    claim_adapter,
):
    """Передаёт исследование новому Worker после аварии."""
    previous = expired_assignment

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == previous.run_id
    assert assignment.tenant_id == previous.tenant_id
    assert assignment.worker_id == "worker-02"

    assert assignment.attempt == previous.attempt + 1
    assert assignment.fence == previous.fence + 1

    assert assignment.lease_until > previous.lease_until
    assert assignment.lease_until <= assignment.deadline_at


async def test_reclaim_preserves_capacity(
    reclaim_database,
    expired_assignment,
    claim_adapter,
):
    """Восстанавливает Run без выделения второго active slot."""
    _, connection, _ = reclaim_database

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
        expired_assignment.tenant_id,
    )

    shards_before = await connection.fetch(
        shard_query,
    )

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert len(response.assignments) == 1

    tenant_after = await connection.fetchrow(
        tenant_query,
        expired_assignment.tenant_id,
    )

    shards_after = await connection.fetch(
        shard_query,
    )

    assert tenant_before == tenant_after
    assert shards_before == shards_after


async def test_reclaim_rejects_previous_worker(
    expired_assignment,
    claim_adapter,
    heartbeat_adapter,
):
    """Отклоняет Heartbeat предыдущего поколения."""
    previous = expired_assignment

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert len(response.assignments) == 1

    result = await heartbeat_adapter.heartbeat_batch(
        request=HeartbeatBatchDTO(
            worker_id=previous.worker_id,
            items=(
                HeartbeatItemDTO(
                    run_id=previous.run_id,
                    tenant_id=previous.tenant_id,
                    fence=previous.fence,
                ),
            ),
        ),
    )

    assert result.extended_count == 0

    assert result.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)


async def test_reclaim_command_is_idempotent(
    expired_assignment,
    claim_adapter,
):
    """Не увеличивает fence при повторе команды Reclaim."""
    request = build_claim(
        worker_id="worker-02",
        max_n=1,
    )

    first = await execute_claim(
        claim_adapter,
        request,
    )

    second = await execute_claim(
        claim_adapter,
        request,
    )

    assert len(first.assignments) == 1

    assert first.assignments == second.assignments

    assert first.execution_contexts == (second.execution_contexts)

    assert first.assignments[0].fence == (expired_assignment.fence + 1)


async def test_concurrent_reclaim_has_single_owner(
    expired_assignment,
    claim_adapter,
):
    """Не передаёт одно исследование нескольким Worker."""
    requests = [
        build_claim(
            worker_id=f"replacement-worker-{index}",
            max_n=1,
        )
        for index in range(5)
    ]

    responses = await asyncio.gather(
        *(
            execute_claim(
                claim_adapter,
                request,
            )
            for request in requests
        )
    )

    assignments = [
        assignment for response in responses for assignment in response.assignments
    ]

    assert len(assignments) == 1

    assert assignments[0].run_id == (expired_assignment.run_id)

    assert assignments[0].fence == (expired_assignment.fence + 1)


async def test_reclaim_rolls_back_when_receipt_fails(
    reclaim_database,
    expired_assignment,
    claim_adapter,
    monkeypatch,
):
    """Откатывает смену Worker при ошибке сохранения receipt."""
    from src.infrastructure.postgres.repositories.execution_command_repository import (
        ExecutionCommandRepository,
    )

    _, connection, _ = reclaim_database

    query = """
        SELECT *
        FROM ai_run_leases
        WHERE run_id = $1
    """

    before = await connection.fetchrow(
        query,
        expired_assignment.run_id,
    )

    async def fail_complete(*args, **kwargs):
        """Имитирует ошибку сохранения durable receipt."""
        raise RuntimeError("Receipt write failed")

    monkeypatch.setattr(
        ExecutionCommandRepository,
        "complete",
        fail_complete,
    )

    with pytest.raises(
        RuntimeError,
        match="Receipt write failed",
    ):
        await execute_claim(
            claim_adapter,
            build_claim(
                worker_id="worker-02",
                max_n=1,
            ),
        )

    after = await connection.fetchrow(
        query,
        expired_assignment.run_id,
    )

    assert before == after

    run = await connection.fetchrow(
        """
        SELECT status, attempt, fence
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        expired_assignment.run_id,
    )

    assert run["status"] == "running"
    assert run["attempt"] == expired_assignment.attempt
    assert run["fence"] == expired_assignment.fence


async def test_reclaim_cannot_replace_active_lease(
    reclaim_database,
    reclaim_claim_pool,
    claim_adapter,
):
    """Запрещает прямой перехват действующей Lease."""
    _, connection, _ = reclaim_database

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

    assert len(response.assignments) == 1

    async with (
        reclaim_claim_pool.session_factory() as session,
        session.begin(),
    ):
        await bind_worker_context(
            session,
            "worker-02",
        )

        result = await session.execute(
            text(
                """
                UPDATE public.ai_run_leases
                SET worker_id = 'worker-02',
                    fence = fence + 1
                WHERE run_id = :run_id
                """
            ),
            {"run_id": run_id},
        )

        assert result.rowcount == 0

    owner = await connection.fetchval(
        """
        SELECT worker_id
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert owner == "worker-01"


async def test_reclaim_cannot_increment_active_run_fence(
    reclaim_database,
    reclaim_claim_pool,
    claim_adapter,
):
    """Запрещает изменение fence при действующей Lease."""
    _, connection, _ = reclaim_database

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

    assert len(response.assignments) == 1

    async with reclaim_claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await bind_worker_context(
                    session,
                    "worker-02",
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_research_runs
                        SET
                            fence = fence + 1,
                            attempt = attempt + 1,
                            event_seq = event_seq + 1
                        WHERE run_id = :run_id
                        """
                    ),
                    {"run_id": run_id},
                )

    assert exc.value.orig.sqlstate == "42501"


async def test_reclaim_rejects_invalid_fence_transition(
    reclaim_claim_pool,
    expired_assignment,
):
    """Запрещает произвольное увеличение поколения."""
    async with reclaim_claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await bind_worker_context(
                    session,
                    "worker-02",
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_research_runs
                        SET
                            fence = fence + 10,
                            attempt = attempt + 1,
                            event_seq = event_seq + 1
                        WHERE run_id = :run_id
                        """
                    ),
                    {
                        "run_id": expired_assignment.run_id,
                    },
                )

    assert exc.value.orig.sqlstate == "42501"


async def test_reclaim_cannot_change_started_at(
    reclaim_claim_pool,
    expired_assignment,
):
    """Запрещает изменение первоначального времени запуска."""
    async with reclaim_claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await bind_worker_context(
                    session,
                    "worker-02",
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_research_runs
                        SET
                            fence = fence + 1,
                            attempt = attempt + 1,
                            event_seq = event_seq + 1,
                            started_at = clock_timestamp()
                        WHERE run_id = :run_id
                        """
                    ),
                    {
                        "run_id": expired_assignment.run_id,
                    },
                )

    assert exc.value.orig.sqlstate == "42501"


async def test_reclaim_cannot_commit_without_lease_update(
    reclaim_database,
    reclaim_claim_pool,
    expired_assignment,
):
    """Запрещает COMMIT несогласованного поколения владения."""
    _, connection, _ = reclaim_database

    async with reclaim_claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await bind_worker_context(
                    session,
                    "worker-02",
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_research_runs
                        SET
                            fence = fence + 1,
                            attempt = attempt + 1,
                            event_seq = event_seq + 1
                        WHERE run_id = :run_id
                        """
                    ),
                    {
                        "run_id": expired_assignment.run_id,
                    },
                )

                # Намеренно не обновляем Lease.
                # Deferred trigger должен отклонить COMMIT.

    assert exc.value.orig.sqlstate == "23514"

    fence = await connection.fetchval(
        """
        SELECT fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        expired_assignment.run_id,
    )

    assert fence == expired_assignment.fence


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM public.ai_llm_operations",
        "SELECT * FROM public.ai_run_checkpoints",
        "DELETE FROM public.ai_run_leases",
    ],
)
async def test_reclaim_preserves_restricted_permissions(
    reclaim_claim_pool,
    statement,
):
    """Сохраняет минимальные полномочия Claim."""
    async with reclaim_claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await bind_worker_context(
                    session,
                    "worker-02",
                )

                await session.execute(text(statement))

    assert exc.value.orig.sqlstate == "42501"


async def test_reclaim_rejects_existing_checkpoint(
    reclaim_database,
    expired_assignment,
    claim_adapter,
):
    """Не начинает выполнение заново при наличии checkpoint."""
    _, connection, _ = reclaim_database

    await connection.execute(
        """
        INSERT INTO public.ai_run_checkpoints (
            run_id,
            node,
            state
        )
        VALUES (
            $1,
            'supervisor',
            '{}'::JSONB
        )
        """,
        expired_assignment.run_id,
    )

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert response.no_work

    owner = await connection.fetchval(
        """
        SELECT worker_id
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        expired_assignment.run_id,
    )

    assert owner == expired_assignment.worker_id


async def test_reclaim_rejects_resource_usage(
    reclaim_database,
    expired_assignment,
    claim_adapter,
):
    """Запрещает небезопасный повтор платных операций."""
    _, connection, _ = reclaim_database

    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET budget_spent_usd = 0.01
        WHERE run_id = $1
        """,
        expired_assignment.run_id,
    )

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert response.no_work


async def test_reclaim_creates_run_event(
    reclaim_database,
    expired_assignment,
    claim_adapter,
):
    """Сохраняет событие нового поколения выполнения."""
    _, connection, _ = reclaim_database

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert len(response.assignments) == 1

    event = await connection.fetchrow(
        """
        SELECT
            type,
            payload ->> 'attempt' AS attempt,
            payload ->> 'fence' AS fence
        FROM public.ai_run_events
        WHERE run_id = $1
        ORDER BY seq DESC
        LIMIT 1
        """,
        expired_assignment.run_id,
    )

    assert event["type"] == "run_reclaimed"

    assert int(event["attempt"]) == (expired_assignment.attempt + 1)

    assert int(event["fence"]) == (expired_assignment.fence + 1)


@pytest.mark.parametrize(
    ("table_name", "trigger_name"),
    [
        (
            "ai_research_runs",
            "ai_guard_claim_run_transition",
        ),
        (
            "ai_run_leases",
            "ai_guard_claim_lease_transition",
        ),
        (
            "ai_research_runs",
            "ai_validate_reclaimed_ownership",
        ),
    ],
)
async def test_claim_pool_rejects_disabled_reclaim_trigger(
    reclaim_database,
    reclaim_claim_pool,
    table_name,
    trigger_name,
):
    """Запрещает запуск Claim Pool без защиты переходов."""
    _, connection, _ = reclaim_database

    await reclaim_claim_pool.stop()

    await connection.execute(
        f"""
        ALTER TABLE public.{table_name}
        DISABLE TRIGGER {trigger_name}
        """
    )

    try:
        with pytest.raises(
            PostgresRuntimeRoleError,
            match="Disabled trigger",
        ):
            await reclaim_claim_pool.start()

    finally:
        await reclaim_claim_pool.stop()

        await connection.execute(
            f"""
            ALTER TABLE public.{table_name}
            ENABLE TRIGGER {trigger_name}
            """
        )


async def test_reclaim_rejects_exhausted_attempts(
    reclaim_database,
    exhausted_assignment,
    claim_adapter,
):
    """Не восстанавливает исследования без оставшихся попыток."""
    _, connection, _ = reclaim_database

    assignment = exhausted_assignment

    response = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-attempt-4",
            max_n=1,
        ),
    )

    assert response.finalized
    assert response.no_work
    assert not response.assignments
    assert not response.execution_contexts

    run = await connection.fetchrow(
        """
        SELECT
            status,
            attempt,
            fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    assert run is not None

    assert run["status"] == "running"
    assert run["attempt"] == 3
    assert run["fence"] == assignment.fence

    lease = await connection.fetchrow(
        """
        SELECT
            worker_id,
            fence,
            lease_until <= clock_timestamp() AS expired
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    assert lease is not None

    assert lease["worker_id"] == assignment.worker_id
    assert lease["fence"] == assignment.fence
    assert lease["expired"] is True


async def test_reclaim_database_rejects_attempts_overflow(
    reclaim_database,
    exhausted_assignment,
    reclaim_claim_pool,
):
    """Защищает лимит attempts независимо от Application Layer."""
    _, connection, _ = reclaim_database

    assignment = exhausted_assignment

    async with reclaim_claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await bind_worker_context(
                    session,
                    "worker-attempt-4",
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_research_runs
                        SET
                            attempt = attempt + 1,
                            fence = fence + 1,
                            event_seq = event_seq + 1
                        WHERE run_id = :run_id
                        """
                    ),
                    {
                        "run_id": assignment.run_id,
                    },
                )

    assert exc.value.orig.sqlstate == "42501"

    assert "Maximum research attempts exceeded" in str(
        exc.value,
    )

    # Проверяем, что запрещённая операция
    # не изменила состояние исследования.
    run = await connection.fetchrow(
        """
        SELECT
            status,
            attempt,
            fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        assignment.run_id,
    )

    assert run is not None

    assert run["status"] == "running"
    assert run["attempt"] == 3
    assert run["fence"] == assignment.fence


async def test_concurrent_heartbeat_and_reclaim(
    expired_assignment,
    claim_adapter,
    heartbeat_adapter,
):
    """Не позволяет старому Worker восстановить истёкшую Lease."""
    previous = expired_assignment

    heartbeat_request = HeartbeatBatchDTO(
        worker_id=previous.worker_id,
        items=(
            HeartbeatItemDTO(
                run_id=previous.run_id,
                tenant_id=previous.tenant_id,
                fence=previous.fence,
            ),
        ),
    )

    claim_request = build_claim(
        worker_id="worker-02",
        max_n=1,
    )

    heartbeat, claim = await asyncio.gather(
        heartbeat_adapter.heartbeat_batch(
            request=heartbeat_request,
        ),
        execute_claim(
            claim_adapter,
            claim_request,
        ),
    )

    assert heartbeat.results[0].status == (LeaseHeartbeatStatus.LEASE_LOST)

    assert heartbeat.extended_count == 0

    # Reclaim использует SKIP LOCKED.
    # При занятой записи первая команда может вернуть no_work.
    if claim.no_work:
        claim = await execute_claim(
            claim_adapter,
            build_claim(
                worker_id="worker-02",
                max_n=1,
            ),
        )

    assert len(claim.assignments) == 1

    assignment = claim.assignments[0]

    assert assignment.run_id == previous.run_id

    assert assignment.worker_id == "worker-02"

    assert assignment.fence == previous.fence + 1


async def test_reclaimed_worker_can_extend_lease(
    expired_assignment,
    claim_adapter,
    heartbeat_adapter,
):
    """Разрешает Heartbeat новому поколению Worker."""
    claim = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert len(claim.assignments) == 1

    assignment = claim.assignments[0]

    heartbeat = await heartbeat_adapter.heartbeat_batch(
        request=HeartbeatBatchDTO(
            worker_id=assignment.worker_id,
            items=(
                HeartbeatItemDTO(
                    run_id=assignment.run_id,
                    tenant_id=assignment.tenant_id,
                    fence=assignment.fence,
                ),
            ),
        ),
    )

    assert heartbeat.extended_count == 1

    assert heartbeat.results[0].status == (LeaseHeartbeatStatus.EXTENDED)

    assert heartbeat.results[0].fence == assignment.fence

    assert heartbeat.results[0].lease_until is not None

    assert heartbeat.results[0].lease_until >= assignment.lease_until


async def test_reclaim_trigger_enabled_type(
    reclaim_claim_pool,
):
    """Проверяет корректное преобразование статуса PostgreSQL trigger."""
    trigger_names = (
        "ai_guard_claim_run_transition",
        "ai_guard_claim_lease_transition",
        "ai_validate_reclaimed_ownership",
    )

    async with reclaim_claim_pool.session_factory() as session:
        result = await session.execute(
            select(
                PG_TRIGGER.c.tgname,
                cast(
                    PG_TRIGGER.c.tgenabled,
                    String(),
                ).label("enabled"),
            ).where(
                PG_TRIGGER.c.tgname.in_(trigger_names),
            )
        )

        rows = result.mappings().all()

    assert len(rows) == 3

    for row in rows:
        assert isinstance(row["enabled"], str)
        assert row["enabled"] in ("O", "A")
