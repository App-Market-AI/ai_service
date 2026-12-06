import os
from decimal import Decimal

import pytest

from tests.helpers.multiprocess_scheduler import (
    ProcessClaimRequest,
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


async def test_multiprocess_scheduler_prefers_lower_vruntime(
    scheduler_database,
):
    """Выбирает tenant с меньшим виртуальным временем."""
    database, connection, password = scheduler_database

    preferred_run = await seed_tenant(
        connection,
        tenant_id=125,
    )

    delayed_run = await seed_tenant(
        connection,
        tenant_id=133,
    )

    await connection.execute(
        """
        UPDATE public.ai_tenant_capacity
        SET virtual_runtime = 100
        WHERE tenant_id = 133
        """
    )

    results = await execute_concurrent_claims(
        (
            ProcessClaimRequest(
                database=database,
                password=password,
                worker_id="worker-01",
                max_n=1,
            ),
        ),
    )

    assignments = results[0].assignments

    assert len(assignments) == 1

    assert assignments[0].run_id == preferred_run

    assert assignments[0].run_id != delayed_run


async def test_multiprocess_scheduler_updates_vruntime(
    scheduler_database,
):
    """Учитывает Fair-share стоимость назначения."""
    database, connection, password = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    before = await connection.fetchval(
        """
        SELECT virtual_runtime
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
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

    after = await connection.fetchval(
        """
        SELECT virtual_runtime
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    assert after > before


async def test_multiprocess_weighted_vruntime_accounting(
    scheduler_database,
):
    """Учитывает веса tenant при многопроцессном назначении."""
    database, connection, password = scheduler_database

    first_run = await seed_tenant(
        connection,
        tenant_id=125,
    )

    second_run = await seed_tenant(
        connection,
        tenant_id=126,
    )

    await connection.execute(
        """
        UPDATE public.ai_tenant_capacity
        SET weight = 1
        WHERE tenant_id = 125
        """
    )

    await connection.execute(
        """
        UPDATE public.ai_tenant_capacity
        SET weight = 2
        WHERE tenant_id = 126
        """
    )

    before = {
        row["tenant_id"]: row["virtual_runtime"]
        for row in await connection.fetch(
            """
            SELECT tenant_id, virtual_runtime
            FROM public.ai_tenant_capacity
            WHERE tenant_id IN (125, 126)
            """
        )
    }

    assigned_runs = set()

    # Выполняем ограниченное количество волн Claim,
    # поскольку SKIP LOCKED допускает пустые назначения.
    for iteration in range(5):
        results = await execute_concurrent_claims(
            tuple(
                ProcessClaimRequest(
                    database=database,
                    password=password,
                    worker_id=f"worker-{iteration}-{index}",
                )
                for index in range(2)
            ),
        )

        for result in results:
            for assignment in result.assignments:
                assert assignment.run_id not in assigned_runs

                assigned_runs.add(assignment.run_id)

        if assigned_runs == {first_run, second_run}:
            break

    assert assigned_runs == {
        first_run,
        second_run,
    }

    after = {
        row["tenant_id"]: row["virtual_runtime"]
        for row in await connection.fetch(
            """
            SELECT tenant_id, virtual_runtime
            FROM public.ai_tenant_capacity
            WHERE tenant_id IN (125, 126)
            """
        )
    }

    first_delta = after[125] - before[125]
    second_delta = after[126] - before[126]

    assert first_delta > 0
    assert second_delta > 0

    assert first_delta == second_delta * Decimal(2)
