import os

import pytest

from tests.helpers.postgres_migrations import (
    D04_REVISION,
    D07_REVISION,
    connect_database,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_ADMISSION_TESTS") != "1",
        reason="Admission migration tests require PostgreSQL",
    ),
]


async def test_admission_migration_preserves_tenant(
    migration_database,
):
    """Проверяет сохранение существующих tenant capacity."""
    await run_alembic(
        migration_database,
        "upgrade",
        D04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await connection.execute(
            """
            INSERT INTO ai_tenant_capacity (
                tenant_id,
                max_active,
                max_pending_admission,
                max_outstanding,
                weight,
                virtual_runtime
            )
            VALUES (125, 5, 20, 25, 3, 12.5)
            """
        )

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        row = await connection.fetchrow(
            """
            SELECT *
            FROM ai_tenant_capacity
            WHERE tenant_id = 125
            """
        )

        assert row["admission_enabled"] is True

        assert row["max_active"] == 5
        assert row["max_pending_admission"] == 20
        assert row["max_outstanding"] == 25
        assert row["weight"] == 3
        assert str(row["virtual_runtime"]) == "12.500000000000"

    finally:
        await connection.close()


async def test_admission_downgrade_protects_disabled_tenant(
    migration_database,
):
    """Запрещает потерю настройки заблокированного tenant."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await connection.execute(
            """
            INSERT INTO ai_tenant_capacity (
                tenant_id,
                max_active,
                max_pending_admission,
                max_outstanding,
                admission_enabled
            )
            VALUES (125, 5, 20, 25, FALSE)
            """
        )

        result = await run_alembic(
            migration_database,
            "downgrade",
            D04_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Unsafe admission downgrade: disabled tenants exist" in result.stderr

        enabled = await connection.fetchval(
            """
            SELECT admission_enabled
            FROM ai_tenant_capacity
            WHERE tenant_id = 125
            """
        )

        assert enabled is False

    finally:
        await connection.close()


async def test_admission_downgrade_and_reupgrade(
    migration_database,
):
    """Проверяет обратимость миграции на пустой базе."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    await run_alembic(
        migration_database,
        "downgrade",
        D04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        column_exists = await connection.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'ai_tenant_capacity'
                  AND column_name = 'admission_enabled'
            )
            """
        )

        assert column_exists is False

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )


async def test_admission_metadata_matches_database(
    migration_database,
):
    """Проверяет актуальную ORM metadata."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )
