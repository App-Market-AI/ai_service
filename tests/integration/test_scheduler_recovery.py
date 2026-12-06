import asyncio
import os

import pytest

from tests.helpers.multiprocess_scheduler import (
    ProcessClaimRequest,
    execute_and_kill_transaction,
    execute_claim_and_kill_worker,
    execute_concurrent_claims,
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


async def test_multiprocess_reclaim_has_single_owner(
    scheduler_database,
):
    """Перехватывает истёкшую Lease только одним процессом."""
    database, connection, password = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    original_results = await execute_concurrent_claims(
        (
            ProcessClaimRequest(
                database=database,
                password=password,
                worker_id="original-worker",
            ),
        ),
    )

    original = original_results[0].assignments[0]

    assert original.run_id == run_id

    capacity_before = await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    # Имитируем истечение Lease после остановки процесса.
    await connection.execute(
        """
        UPDATE public.ai_run_leases
        SET
            heartbeat_at =
                clock_timestamp() - interval '120 seconds',
            lease_until =
                clock_timestamp() - interval '60 seconds'
        WHERE run_id = $1
        """,
        run_id,
    )

    requests = tuple(
        ProcessClaimRequest(
            database=database,
            password=password,
            worker_id=f"replacement-worker-{index}",
        )
        for index in range(4)
    )

    results = await execute_concurrent_claims(
        requests,
    )

    assignments = [
        assignment for result in results for assignment in result.assignments
    ]

    assert len(assignments) == 1

    assignment = assignments[0]

    assert assignment.run_id == original.run_id

    assert assignment.worker_id != original.worker_id

    assert assignment.fence == original.fence + 1

    assert assignment.attempt == original.attempt + 1

    capacity_after = await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    assert capacity_before == capacity_after

    lease = await connection.fetchrow(
        """
        SELECT worker_id, fence
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert lease["worker_id"] == assignment.worker_id

    assert lease["fence"] == assignment.fence


async def test_multiprocess_reclaims_killed_worker(
    scheduler_database,
):
    """Восстанавливает исследование после принудительной остановки Worker."""
    database, connection, password = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    original_result = await execute_claim_and_kill_worker(
        ProcessClaimRequest(
            database=database,
            password=password,
            worker_id="crashed-worker",
            max_n=1,
        ),
    )

    assert len(original_result.assignments) == 1

    original = original_result.assignments[0]

    assert original.run_id == run_id
    assert original.fence == 1
    assert original.attempt == 1

    tenant_before = await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    shards_before = await connection.fetch(
        """
        SELECT *
        FROM public.ai_capacity_shard
        ORDER BY shard_id
        """
    )

    # До истечения Lease исследование нельзя перехватить.
    active_results = await execute_concurrent_claims(
        (
            ProcessClaimRequest(
                database=database,
                password=password,
                worker_id="early-replacement",
            ),
        ),
    )

    assert not active_results[0].assignments

    # Ускоряем истечение Lease для интеграционного теста.
    await connection.execute(
        """
        UPDATE public.ai_run_leases
        SET
            heartbeat_at =
                clock_timestamp() - interval '120 seconds',
            lease_until =
                clock_timestamp() - interval '60 seconds'
        WHERE run_id = $1
        """,
        run_id,
    )

    results = await execute_concurrent_claims(
        tuple(
            ProcessClaimRequest(
                database=database,
                password=password,
                worker_id=f"replacement-{index}",
            )
            for index in range(4)
        ),
    )

    assignments = [
        assignment for result in results for assignment in result.assignments
    ]

    assert len(assignments) == 1

    replacement = assignments[0]

    assert replacement.run_id == original.run_id
    assert replacement.worker_id != original.worker_id
    assert replacement.fence == original.fence + 1
    assert replacement.attempt == original.attempt + 1

    tenant_after = await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    shards_after = await connection.fetch(
        """
        SELECT *
        FROM public.ai_capacity_shard
        ORDER BY shard_id
        """
    )

    assert tenant_before == tenant_after
    assert shards_before == shards_after

    lease = await connection.fetchrow(
        """
        SELECT worker_id, fence
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert lease is not None
    assert lease["worker_id"] == replacement.worker_id
    assert lease["fence"] == replacement.fence


async def test_multiprocess_kill_rolls_back_transaction(
    scheduler_database,
):
    """Откатывает незавершённую транзакцию после аварии процесса."""
    database, connection, _ = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    before = await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    result = await execute_and_kill_transaction(
        database,
        125,
    )

    assert result["pid"] != os.getpid()

    assert result["virtual_runtime"] == (before["virtual_runtime"] + 100)

    # PostgreSQL может обнаружить закрытие соединения
    # немного позже завершения дочернего процесса.
    async with asyncio.timeout(10):
        while await connection.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_stat_activity
                WHERE pid = $1
            )
            """,
            result["backend_pid"],
        ):
            await asyncio.sleep(0.05)

    async with connection.transaction():
        after = await connection.fetchrow(
            """
            SELECT *
            FROM public.ai_tenant_capacity
            WHERE tenant_id = 125
            FOR UPDATE NOWAIT
            """
        )

        assert before == after
