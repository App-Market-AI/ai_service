import os

import pytest

from tests.helpers.postgres_migrations import (
    connect_database,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_REGISTRY_RLS_TESTS") != "1",
        reason="Requires isolated PostgreSQL migration database",
    ),
]


async def test_alembic_upgrade_persists_schema(
    migration_database,
):
    """Проверяет сохранение схемы после закрытия подключения Alembic."""
    result = await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    assert result.returncode == 0

    connection = await connect_database(
        migration_database,
    )

    try:
        tables = await connection.fetch(
            """
            SELECT tablename
            FROM pg_catalog.pg_tables
            WHERE schemaname = 'public'
            """
        )

        actual_tables = {row["tablename"] for row in tables}

        required_tables = {
            "alembic_version",
            "ai_research_runs",
            "ai_run_leases",
            "ai_run_events",
            "ai_run_results",
            "ai_run_metrics",
            "ai_run_evidence",
            "ai_run_checkpoints",
            "ai_llm_operations",
            "ai_tenant_capacity",
            "ai_capacity_shard",
            "ai_capacity_topology",
        }

        assert required_tables <= actual_tables, (
            f"Missing tables: {required_tables - actual_tables}"
        )

        revision = await connection.fetchval(
            """
            SELECT version_num
            FROM public.alembic_version
            """
        )

        assert revision is not None

    finally:
        await connection.close()

    # Повторный upgrade должен завершаться успешно.
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    # Проверяем состояние через новое физическое подключение.
    connection = await connect_database(
        migration_database,
    )

    try:
        current_revision = await connection.fetchval(
            """
            SELECT version_num
            FROM public.alembic_version
            """
        )

        assert current_revision == revision

    finally:
        await connection.close()
