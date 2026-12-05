import os

import pytest

from tests.helpers.postgres_migrations import (
    V3_04_REVISION,
    V3_05_REVISION,
    connect_database,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_SHARD_CAPACITY_REPOSITORY_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def test_remove_legacy_capacity(
    migration_database,
):
    """Удаляет legacy table после проверки topology."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        assert (
            await connection.fetchval(
                """
            SELECT to_regclass(
                'public.ai_global_capacity'
            )::text
            """
            )
            is None
        )

        assert (
            await connection.fetchval(
                """
            SELECT COUNT(*)
            FROM ai_capacity_shard
            """
            )
            == 8
        )

        assert (
            await connection.fetchval(
                """
            SELECT SUM(max_active)
            FROM ai_capacity_shard
            """
            )
            == 200
        )

    finally:
        await connection.close()


async def test_cutover_rejects_legacy_mismatch(
    migration_database,
):
    """Запрещает удаление несогласованной legacy capacity."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await connection.execute(
            """
            UPDATE ai_global_capacity
            SET pending_runs = 1
            WHERE singleton_id = 1
            """
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            V3_05_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Legacy and sharded capacity mismatch" in result.stderr

        assert (
            await connection.fetchval("SELECT version_num FROM alembic_version")
            == V3_04_REVISION
        )

        assert (
            await connection.fetchval(
                """
            SELECT to_regclass(
                'public.ai_global_capacity'
            )::text
            """
            )
            == "ai_global_capacity"
        )

    finally:
        await connection.close()


async def test_cutover_downgrade(
    migration_database,
):
    """Восстанавливает legacy table из новой topology."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    await run_alembic(
        migration_database,
        "downgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        legacy = await connection.fetchrow(
            """
            SELECT *
            FROM ai_global_capacity
            WHERE singleton_id = 1
            """
        )

        assert legacy["max_active"] == 200

        assert legacy["max_pending_admission"] == 1000

        assert legacy["max_outstanding"] == 1200

        assert legacy["pending_runs"] == 0

        assert legacy["active_runs"] == 0

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )


async def test_cutover_metadata_matches_database(
    migration_database,
):
    """Проверяет актуальное соответствие ORM и PostgreSQL."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )
