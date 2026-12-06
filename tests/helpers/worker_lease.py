from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def assert_lease_registry_consistent(
    session: AsyncSession,
) -> None:
    """Проверяет согласованность ResearchRun и Worker Lease."""
    result = await session.execute(
        text(
            """
            SELECT COUNT(*)
            FROM ai_research_runs AS run
            LEFT JOIN ai_run_leases AS lease
                ON lease.run_id = run.run_id
            WHERE (
                run.status = 'running'
                AND (
                    lease.run_id IS NULL
                    OR lease.fence <> run.fence
                    OR lease.lease_until > run.deadline_at
                    OR lease.heartbeat_at >= lease.lease_until
                )
            )
            OR (
                run.status <> 'running'
                AND lease.run_id IS NOT NULL
            )
            """
        )
    )

    mismatches = result.scalar_one()

    assert mismatches == 0, f"Lease registry mismatches: {mismatches}"
