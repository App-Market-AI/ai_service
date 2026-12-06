import os
from uuid import uuid4

import pytest

from tests.helpers.multiprocess_scheduler import (
    ProcessClaimRequest,
    assert_capacity_consistency,
    execute_concurrent_claims,
)
from tests.helpers.postgres_migrations import (
    connect_database,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_MULTIPROCESS_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def test_multiprocess_claim_has_single_owner(
    scheduler_database,
):
    """Не назначает исследование нескольким процессам."""
    database, connection, password = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    requests = tuple(
        ProcessClaimRequest(
            database=database,
            password=password,
            worker_id=f"worker-{index}",
        )
        for index in range(4)
    )

    results = await execute_concurrent_claims(
        requests,
    )

    # Подтверждаем выполнение в независимых процессах.
    assert len({result.pid for result in results}) == 4

    assert all(result.pid != os.getpid() for result in results)

    assignments = [
        assignment for result in results for assignment in result.assignments
    ]

    assert len(assignments) == 1

    assignment = assignments[0]

    assert assignment.run_id == run_id

    assert assignment.attempt == 1

    assert assignment.fence == 1

    lease = await connection.fetchrow(
        """
        SELECT worker_id, fence
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert lease is not None

    assert lease["worker_id"] == assignment.worker_id

    assert lease["fence"] == assignment.fence


async def test_multiprocess_claim_is_idempotent(
    scheduler_database,
):
    """Не выполняет одну команду Claim несколько раз."""
    database, connection, password = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    command_id = uuid4()

    requests = tuple(
        ProcessClaimRequest(
            database=database,
            password=password,
            worker_id="worker-01",
            claim_request_id=command_id,
        )
        for _ in range(3)
    )

    results = await execute_concurrent_claims(
        requests,
    )

    assert len({result.pid for result in results}) == 3

    first = results[0].assignments

    assert len(first) == 1

    assert first[0].run_id == run_id

    assert all(result.assignments == first for result in results)

    receipt_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM public.ai_execution_commands
        WHERE command_id = $1
        """,
        command_id,
    )

    assert receipt_count == 1

    run = await connection.fetchrow(
        """
        SELECT status, attempt, fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert tuple(run) == (
        "running",
        1,
        1,
    )


async def test_multiprocess_claim_preserves_capacity(
    scheduler_database,
):
    """Сохраняет согласованность Capacity при конкурентном Claim."""
    database, connection, password = scheduler_database

    tenant_ids = (
        125,
        126,
        127,
        128,
    )

    expected_runs = set()

    for tenant_id in tenant_ids:
        run_id = await seed_tenant(
            connection,
            tenant_id=tenant_id,
        )

        expected_runs.add(run_id)

    requests = tuple(
        ProcessClaimRequest(
            database=database,
            password=password,
            worker_id=f"worker-{index}",
        )
        for index in range(8)
    )

    results = await execute_concurrent_claims(
        requests,
    )

    assignments = [
        assignment for result in results for assignment in result.assignments
    ]

    assigned_runs = {assignment.run_id for assignment in assignments}

    assert len(assignments) == len(assigned_runs)

    assert assigned_runs <= expected_runs

    # SKIP LOCKED допускает пустые результаты.
    # Поэтому проверяем фактические назначения.
    assert assignments

    assigned_tenants = {assignment.tenant_id for assignment in assignments}

    for tenant_id in tenant_ids:
        capacity = await connection.fetchrow(
            """
            SELECT pending_runs, active_runs
            FROM public.ai_tenant_capacity
            WHERE tenant_id = $1
            """,
            tenant_id,
        )

        if tenant_id in assigned_tenants:
            assert tuple(capacity) == (0, 1)

        else:
            assert tuple(capacity) == (1, 0)

    shard_capacity = await connection.fetchrow(
        """
        SELECT
            SUM(pending_runs),
            SUM(active_runs)
        FROM public.ai_capacity_shard
        """
    )

    assert tuple(shard_capacity) == (
        len(expected_runs) - len(assignments),
        len(assignments),
    )

    lease_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM public.ai_run_leases
        """
    )

    assert lease_count == len(assignments)


async def test_multiprocess_claim_skips_locked_shard(
    scheduler_database,
):
    """Пропускает заблокированный shard в другом процессе."""
    database, connection, password = scheduler_database

    locked_run = await seed_tenant(
        connection,
        tenant_id=125,
    )

    available_run = await seed_tenant(
        connection,
        tenant_id=126,
    )

    blocker = await connect_database(database)

    try:
        async with blocker.transaction():
            await blocker.execute(
                """
                SELECT shard_id
                FROM public.ai_capacity_shard
                WHERE shard_id = 5
                FOR UPDATE
                """
            )

            results = await execute_concurrent_claims(
                (
                    ProcessClaimRequest(
                        database=database,
                        password=password,
                        worker_id="worker-01",
                    ),
                    ProcessClaimRequest(
                        database=database,
                        password=password,
                        worker_id="worker-02",
                    ),
                ),
            )

            assignments = [
                assignment for result in results for assignment in result.assignments
            ]

            assert len(assignments) == 1

            assert assignments[0].run_id == available_run

            assert assignments[0].run_id != locked_run

    finally:
        await blocker.close()


async def test_multiprocess_claim_locked_receipt_times_out(
    scheduler_database,
):
    """Ограничивает ожидание заблокированного durable receipt."""
    database, connection, password = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    command_id = uuid4()

    request = ProcessClaimRequest(
        database=database,
        password=password,
        worker_id="worker-01",
        max_n=1,
        claim_request_id=command_id,
    )

    first = await execute_concurrent_claims(
        (request,),
    )

    assert len(first[0].assignments) == 1

    blocker = await connect_database(database)

    try:
        async with blocker.transaction():
            receipt = await blocker.fetchrow(
                """
                SELECT command_id
                FROM public.ai_execution_commands
                WHERE command_id = $1
                FOR UPDATE
                """,
                command_id,
            )

            assert receipt is not None

            with pytest.raises(AssertionError) as exc:
                await execute_concurrent_claims(
                    (request,),
                    timeout=15,
                )

            message = str(exc.value).lower()

            assert "lock timeout" in message or "locknotavailable" in message, message

    finally:
        await blocker.close()

    # После освобождения блокировки команда
    # должна снова корректно воспроизводиться.
    replay = await execute_concurrent_claims(
        (request,),
    )

    assert replay[0].assignments == first[0].assignments


async def test_multiprocess_claim_under_load(
    scheduler_database,
):
    """Сохраняет согласованность Scheduler под конкурентной нагрузкой."""
    database, connection, password = scheduler_database

    expected_runs = set()

    # Создаём 24 исследования в разных tenant и shard.
    for tenant_id in range(125, 149):
        run_id = await seed_tenant(
            connection,
            tenant_id=tenant_id,
        )

        expected_runs.add(run_id)

    await assert_capacity_consistency(connection)

    assigned_runs = set()

    for iteration in range(8):
        results = await execute_concurrent_claims(
            tuple(
                ProcessClaimRequest(
                    database=database,
                    password=password,
                    worker_id=f"load-{iteration}-{index}",
                    max_n=3,
                )
                for index in range(8)
            ),
        )

        for result in results:
            for assignment in result.assignments:
                assert assignment.run_id in expected_runs

                assert assignment.run_id not in assigned_runs

                assigned_runs.add(
                    assignment.run_id,
                )

        await assert_capacity_consistency(connection)

        if assigned_runs == expected_runs:
            break

    assert assigned_runs == expected_runs

    lease_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM public.ai_run_leases
        """
    )

    assert lease_count == len(expected_runs)

    capacity = await connection.fetchrow(
        """
        SELECT
            SUM(pending_runs),
            SUM(active_runs)
        FROM public.ai_capacity_shard
        """
    )

    assert tuple(capacity) == (
        0,
        len(expected_runs),
    )
