import os

import pytest

from tests.helpers.postgres_migrations import (
    V3_08_REVISION,
    V3_09_REVISION,
    connect_database,
    insert_run,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_WORKER_LEASE_CUTOVER_TESTS") != "1",
        reason="Worker lease cutover requires PostgreSQL",
    ),
]


async def test_legacy_lease_columns_removed(
    migration_database,
):
    """Проверяет удаление legacy Lease-колонок."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_09_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        columns = await connection.fetch(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_research_runs'
            """
        )

        names = {row["column_name"] for row in columns}

        assert "worker_id" not in names

        assert "lease_until" not in names

        assert "fence" in names

        assert "attempt" in names

        assert (
            await connection.fetchval(
                """
            SELECT to_regclass(
                'public.ai_runs_lease_idx'
            )::text
            """
            )
            is None
        )

    finally:
        await connection.close()


async def test_cutover_rejects_missing_lease(
    migration_database,
):
    """Отклоняет cutover при отсутствии обязательной Lease."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_08_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await insert_run(
            connection,
        )

        await connection.execute(
            """
            UPDATE ai_research_runs
            SET
                status = 'running',
                worker_id = 'worker-01',
                attempt = 1,
                fence = 1,
                started_at = now(),
                lease_until = LEAST(
                    deadline_at,
                    now() + interval '60 seconds'
                )
            WHERE run_id = $1
            """,
            run_id,
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            V3_09_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Research lease registry is inconsistent" in result.stderr

        assert (
            await connection.fetchval("SELECT version_num FROM alembic_version")
            == V3_08_REVISION
        )

    finally:
        await connection.close()


async def test_worker_lease_cutover_downgrade(
    migration_database,
):
    """Проверяет обратимость изменения схемы."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_09_REVISION,
    )

    await run_alembic(
        migration_database,
        "downgrade",
        V3_08_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        columns = await connection.fetch(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_research_runs'
            """
        )

        names = {row["column_name"] for row in columns}

        assert "worker_id" in names

        assert "lease_until" in names

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        V3_09_REVISION,
    )


async def test_worker_lease_cutover_metadata(
    migration_database,
):
    """Проверяет соответствие актуальной ORM Metadata."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )
