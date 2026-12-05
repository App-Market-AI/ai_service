from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.research.capacity import CapacityLimits
from src.domain.tenant.shard_capacity import (
    CapacityAllocation,
    ShardCount,
)


async def configure_capacity_limits(
    session: AsyncSession,
    *,
    limits: CapacityLimits,
) -> None:
    """Настраивает глобальную ёмкость пустого тестового registry."""
    if not session.in_transaction():
        raise RuntimeError("Active transaction required")

    topology = (
        await session.execute(
            text(
                """
                SELECT shard_count
                FROM ai_capacity_topology
                WHERE singleton_id = 1
                FOR UPDATE
                """
            )
        )
    ).scalar_one()

    shards = (
        await session.execute(
            text(
                """
                SELECT
                    shard_id,
                    pending_runs,
                    active_runs
                FROM ai_capacity_shard
                ORDER BY shard_id
                FOR UPDATE
                """
            )
        )
    ).all()

    if any(row.pending_runs or row.active_runs for row in shards):
        raise RuntimeError("Test capacity registry must be empty")

    run_count = await session.scalar(
        text(
            """
            SELECT COUNT(*)
            FROM ai_research_runs
            WHERE status IN ('accepted', 'running')
            """
        )
    )

    if run_count:
        raise RuntimeError("Test research registry must be empty")

    allocation = CapacityAllocation.allocate(
        global_limits=limits,
        shard_count=ShardCount(topology),
    )

    if {row.shard_id for row in shards} != {
        shard.shard_id.value for shard in allocation
    }:
        raise RuntimeError("Invalid test capacity topology")

    for shard in allocation:
        await session.execute(
            text(
                """
                UPDATE ai_capacity_shard
                SET
                    max_active = :max_active,
                    max_pending_admission = :max_pending,
                    max_outstanding = :max_outstanding
                WHERE shard_id = :shard_id
                """
            ),
            {
                "shard_id": shard.shard_id.value,
                "max_active": shard.limits.max_active,
                "max_pending": (shard.limits.max_pending_admission),
                "max_outstanding": (shard.limits.max_outstanding),
            },
        )

    await session.execute(
        text(
            """
            UPDATE ai_capacity_topology
            SET
                max_active = :max_active,
                max_pending_admission = :max_pending,
                max_outstanding = :max_outstanding
            WHERE singleton_id = 1
            """
        ),
        {
            "max_active": limits.max_active,
            "max_pending": limits.max_pending_admission,
            "max_outstanding": limits.max_outstanding,
        },
    )


async def assert_capacity_registry_consistent(
    session: AsyncSession,
) -> None:
    """Проверяет согласованность capacity и фактических Run."""
    result = await session.execute(
        text(
            """
            WITH actual_runs AS (
                SELECT
                    tenant_id,
                    COUNT(*) FILTER (
                        WHERE status = 'accepted'
                    ) AS pending_runs,
                    COUNT(*) FILTER (
                        WHERE status = 'running'
                    ) AS active_runs
                FROM ai_research_runs
                WHERE status IN ('accepted', 'running')
                GROUP BY tenant_id
            ),

            tenant_totals AS (
                SELECT
                    shard_id,
                    SUM(pending_runs) AS pending_runs,
                    SUM(active_runs) AS active_runs
                FROM ai_tenant_capacity
                GROUP BY shard_id
            ),

            allocation AS (
                SELECT
                    COUNT(*) AS shard_count,
                    SUM(max_active) AS max_active,
                    SUM(max_pending_admission)
                        AS max_pending_admission,
                    SUM(max_outstanding) AS max_outstanding
                FROM ai_capacity_shard
            )

            SELECT
                (
                    SELECT COUNT(*)
                    FROM ai_tenant_capacity AS tenant
                    FULL OUTER JOIN actual_runs AS actual
                        ON actual.tenant_id = tenant.tenant_id
                    WHERE tenant.tenant_id IS NULL
                       OR tenant.pending_runs
                            <> COALESCE(actual.pending_runs, 0)
                       OR tenant.active_runs
                            <> COALESCE(actual.active_runs, 0)
                ) AS tenant_mismatches,

                (
                    SELECT COUNT(*)
                    FROM ai_capacity_shard AS shard
                    LEFT JOIN tenant_totals AS totals
                        ON totals.shard_id = shard.shard_id
                    WHERE shard.pending_runs
                            <> COALESCE(totals.pending_runs, 0)
                       OR shard.active_runs
                            <> COALESCE(totals.active_runs, 0)
                ) AS shard_mismatches,

                (
                    SELECT COUNT(*)
                    FROM ai_tenant_capacity AS tenant
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE tenant.shard_id IS DISTINCT FROM (
                        tenant.tenant_id % topology.shard_count
                    )
                ) AS mapping_mismatches,

                (
                    SELECT COUNT(*)
                    FROM ai_capacity_topology
                ) AS topology_count,

                (
                    SELECT COUNT(*)
                    FROM ai_capacity_topology AS topology
                    CROSS JOIN allocation
                    WHERE topology.shard_count
                            <> allocation.shard_count
                       OR topology.max_active
                            IS DISTINCT FROM allocation.max_active
                       OR topology.max_pending_admission
                            IS DISTINCT FROM
                                allocation.max_pending_admission
                       OR topology.max_outstanding
                            IS DISTINCT FROM
                                allocation.max_outstanding
                ) AS allocation_mismatches,

                (
                    SELECT COUNT(*)
                    FROM ai_capacity_shard AS shard
                    CROSS JOIN ai_capacity_topology AS topology
                    WHERE shard.shard_id < 0
                       OR shard.shard_id >= topology.shard_count
                ) AS shard_id_mismatches
            """
        )
    )

    row = result.one()

    assert row.topology_count == 1

    assert row.tenant_mismatches == 0

    assert row.shard_mismatches == 0

    assert row.mapping_mismatches == 0

    assert row.allocation_mismatches == 0

    assert row.shard_id_mismatches == 0
