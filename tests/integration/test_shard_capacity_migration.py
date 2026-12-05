import os
from decimal import Decimal

import asyncpg
import pytest

from tests.helpers.postgres_migrations import (
    D07_REVISION,
    V3_04_REVISION,
    connect_database,
    insert_run,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_SHARD_CAPACITY_MIGRATION_TESTS") != "1",
        reason="Shard migration tests require isolated PostgreSQL",
    ),
]


async def insert_tenant(
    connection,
    *,
    tenant_id: int,
    pending: int = 0,
    active: int = 0,
    admission_enabled: bool = True,
    weight: int = 1,
    virtual_runtime: Decimal = Decimal(0),
) -> None:
    """Создаёт tenant capacity в исходной схеме."""
    await connection.execute(
        """
        INSERT INTO ai_tenant_capacity (
            tenant_id,
            pending_runs,
            active_runs,
            max_active,
            max_pending_admission,
            max_outstanding,
            admission_enabled,
            weight,
            virtual_runtime
        )
        VALUES (
            $1,
            $2,
            $3,
            5,
            20,
            25,
            $4,
            $5,
            $6
        )
        """,
        tenant_id,
        pending,
        active,
        admission_enabled,
        weight,
        virtual_runtime,
    )


async def assert_legacy_schema_preserved(
    connection,
) -> None:
    """Проверяет полный rollback неуспешной миграции."""
    revision = await connection.fetchval("SELECT version_num FROM alembic_version")

    assert revision == D07_REVISION

    assert (
        await connection.fetchval(
            """
        SELECT to_regclass(
            'public.ai_capacity_shard'
        )::text
        """
        )
        is None
    )

    assert (
        await connection.fetchval(
            """
        SELECT to_regclass(
            'public.ai_capacity_topology'
        )::text
        """
        )
        is None
    )

    assert not await connection.fetchval(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_tenant_capacity'
              AND column_name = 'shard_id'
        )
        """
    )


async def test_empty_registry_shard_allocation(
    migration_database,
):
    """Создаёт восемь шардов с корректными лимитами."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        topology = await connection.fetchrow(
            """
            SELECT *
            FROM ai_capacity_topology
            WHERE singleton_id = 1
            """
        )

        assert topology["shard_count"] == 8

        assert topology["max_active"] == 200

        assert topology["max_pending_admission"] == 1000

        assert topology["max_outstanding"] == 1200

        shards = await connection.fetch(
            """
            SELECT *
            FROM ai_capacity_shard
            ORDER BY shard_id
            """
        )

        assert len(shards) == 8

        for index, shard in enumerate(shards):
            assert shard["shard_id"] == index

            assert shard["max_active"] == 25

            assert shard["max_pending_admission"] == 125

            assert shard["max_outstanding"] == 150

            assert shard["pending_runs"] == 0

            assert shard["active_runs"] == 0

    finally:
        await connection.close()


async def test_migration_preserves_research_and_counters(
    migration_database,
):
    """Сохраняет существующие Run и их capacity counters."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        first_run = await insert_run(
            connection,
            tenant_id=125,
        )

        running_run = await insert_run(
            connection,
            tenant_id=125,
        )

        second_tenant_run = await insert_run(
            connection,
            tenant_id=133,
        )

        another_shard_run = await insert_run(
            connection,
            tenant_id=126,
        )

        await connection.execute(
            """
            UPDATE ai_research_runs
            SET
                status = 'running',
                attempt = 1,
                fence = 1,
                worker_id = 'worker-01',
                started_at = now(),
                lease_until = LEAST(
                    deadline_at,
                    now() + interval '60 seconds'
                )
            WHERE run_id = $1
            """,
            running_run,
        )

        await insert_tenant(
            connection,
            tenant_id=125,
            pending=1,
            active=1,
            weight=3,
            virtual_runtime=Decimal("12.5"),
        )

        await insert_tenant(
            connection,
            tenant_id=133,
            pending=1,
        )

        await insert_tenant(
            connection,
            tenant_id=126,
            pending=1,
        )

        await connection.execute(
            """
            UPDATE ai_global_capacity
            SET pending_runs = 3,
                active_runs = 1
            WHERE singleton_id = 1
            """
        )

        before = await connection.fetch(
            """
            SELECT
                run_id,
                status,
                attempt,
                fence,
                worker_id,
                lease_until
            FROM ai_research_runs
            ORDER BY run_id
            """
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
        )

        after = await connection.fetch(
            """
            SELECT
                run_id,
                status,
                attempt,
                fence,
                worker_id,
                lease_until
            FROM ai_research_runs
            ORDER BY run_id
            """
        )

        assert before == after

        assert {row["run_id"] for row in after} == {
            first_run,
            running_run,
            second_tenant_run,
            another_shard_run,
        }

        shard_5 = await connection.fetchrow(
            """
            SELECT pending_runs, active_runs
            FROM ai_capacity_shard
            WHERE shard_id = 5
            """
        )

        assert shard_5["pending_runs"] == 2

        assert shard_5["active_runs"] == 1

        shard_6 = await connection.fetchrow(
            """
            SELECT pending_runs, active_runs
            FROM ai_capacity_shard
            WHERE shard_id = 6
            """
        )

        assert shard_6["pending_runs"] == 1

        assert shard_6["active_runs"] == 0

        tenant = await connection.fetchrow(
            """
            SELECT *
            FROM ai_tenant_capacity
            WHERE tenant_id = 125
            """
        )

        assert tenant["shard_id"] == 5

        assert tenant["weight"] == 3

        assert tenant["virtual_runtime"] == Decimal("12.5")

        totals = await connection.fetchrow(
            """
            SELECT
                SUM(pending_runs) AS pending_runs,
                SUM(active_runs) AS active_runs
            FROM ai_capacity_shard
            """
        )

        assert totals["pending_runs"] == 3

        assert totals["active_runs"] == 1

    finally:
        await connection.close()


async def test_migration_preserves_disabled_tenant(
    migration_database,
):
    """Сохраняет блокировку tenant без существующих Run."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_tenant(
            connection,
            tenant_id=125,
            admission_enabled=False,
            weight=4,
            virtual_runtime=Decimal("15.25"),
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
        )

        tenant = await connection.fetchrow(
            """
            SELECT *
            FROM ai_tenant_capacity
            WHERE tenant_id = 125
            """
        )

        assert tenant["shard_id"] == 5

        assert tenant["admission_enabled"] is False

        assert tenant["pending_runs"] == 0

        assert tenant["active_runs"] == 0

        assert tenant["weight"] == 4

        assert tenant["virtual_runtime"] == Decimal("15.25")

    finally:
        await connection.close()


async def test_migration_preserves_custom_global_limits(
    migration_database,
):
    """Переносит реальные глобальные лимиты с остатками."""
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
            UPDATE ai_global_capacity
            SET
                max_active = 203,
                max_pending_admission = 1003,
                max_outstanding = 1206
            WHERE singleton_id = 1
            """
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
        )

        shards = await connection.fetch(
            """
            SELECT *
            FROM ai_capacity_shard
            ORDER BY shard_id
            """
        )

        assert [row["max_active"] for row in shards] == [26, 26, 26, 25, 25, 25, 25, 25]

        assert sum(row["max_active"] for row in shards) == 203

        assert sum(row["max_pending_admission"] for row in shards) == 1003

        assert sum(row["max_outstanding"] for row in shards) == 1206

    finally:
        await connection.close()


async def test_migration_rejects_global_counter_drift(
    migration_database,
):
    """Запрещает перенос несогласованных глобальных counters."""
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
            UPDATE ai_global_capacity
            SET pending_runs = 1
            WHERE singleton_id = 1
            """
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Global capacity counters are inconsistent" in result.stderr

        await assert_legacy_schema_preserved(
            connection,
        )

    finally:
        await connection.close()


async def test_migration_rejects_tenant_counter_drift(
    migration_database,
):
    """Запрещает перенос несогласованных tenant counters."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_tenant(
            connection,
            tenant_id=125,
            pending=1,
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Tenant capacity counters are inconsistent" in result.stderr

        await assert_legacy_schema_preserved(
            connection,
        )

    finally:
        await connection.close()


async def test_migration_rejects_missing_tenant_capacity(
    migration_database,
):
    """Запрещает перенос Run без соответствующей tenant capacity."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_run(
            connection,
            tenant_id=125,
        )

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
            V3_04_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Tenant capacity counters are inconsistent" in result.stderr

        await assert_legacy_schema_preserved(
            connection,
        )

    finally:
        await connection.close()


async def test_migration_rejects_overloaded_shard(
    migration_database,
):
    """Откатывает миграцию при недостаточной ёмкости шарда."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_run(
            connection,
            tenant_id=125,
        )

        await insert_run(
            connection,
            tenant_id=133,
        )

        await insert_tenant(
            connection,
            tenant_id=125,
            pending=1,
        )

        await insert_tenant(
            connection,
            tenant_id=133,
            pending=1,
        )

        await connection.execute(
            """
            UPDATE ai_global_capacity
            SET
                pending_runs = 2,
                active_runs = 0,
                max_active = 8,
                max_pending_admission = 8,
                max_outstanding = 8
            WHERE singleton_id = 1
            """
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Initial shard allocation cannot fit existing runs" in result.stderr

        await assert_legacy_schema_preserved(
            connection,
        )

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM ai_research_runs
            WHERE status = 'accepted'
            """
        )

        assert count == 2

    finally:
        await connection.close()


@pytest.mark.parametrize(
    "query",
    [
        """
        UPDATE ai_capacity_shard
        SET pending_runs = -1
        WHERE shard_id = 0
        """,
        """
        UPDATE ai_capacity_shard
        SET active_runs = -1
        WHERE shard_id = 0
        """,
        """
        UPDATE ai_capacity_shard
        SET active_runs = 26
        WHERE shard_id = 0
        """,
        """
        UPDATE ai_capacity_shard
        SET pending_runs = 151
        WHERE shard_id = 0
        """,
        """
        UPDATE ai_capacity_shard
        SET max_active = 0
        WHERE shard_id = 0
        """,
        """
        UPDATE ai_capacity_shard
        SET max_pending_admission = 151
        WHERE shard_id = 0
        """,
        """
        UPDATE ai_capacity_shard
        SET shard_id = -1
        WHERE shard_id = 0
        """,
    ],
)
async def test_shard_constraints(
    migration_database,
    query,
):
    """Проверяет ограничения целостности shard counters."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        with pytest.raises(
            asyncpg.CheckViolationError,
        ):
            await connection.execute(query)

    finally:
        await connection.close()


async def test_shard_allows_pending_admission_overflow(
    migration_database,
):
    """Разрешает pending overflow в пределах hard limit."""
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
            UPDATE ai_capacity_shard
            SET
                pending_runs = 126,
                active_runs = 24
            WHERE shard_id = 0
            """
        )

        shard = await connection.fetchrow(
            """
            SELECT pending_runs, active_runs
            FROM ai_capacity_shard
            WHERE shard_id = 0
            """
        )

        assert shard["pending_runs"] == 126

        assert shard["active_runs"] == 24

    finally:
        await connection.close()


async def test_tenant_requires_existing_shard(
    migration_database,
):
    """Запрещает tenant mapping на несуществующий shard."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        with pytest.raises(
            asyncpg.ForeignKeyViolationError,
        ):
            await connection.execute(
                """
                INSERT INTO ai_tenant_capacity (
                    tenant_id,
                    shard_id,
                    max_active,
                    max_pending_admission,
                    max_outstanding
                )
                VALUES (
                    125,
                    100,
                    5,
                    20,
                    25
                )
                """
            )

    finally:
        await connection.close()


async def test_tenant_requires_shard_id(
    migration_database,
):
    """Запрещает создание tenant без shard mapping."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        with pytest.raises(
            asyncpg.NotNullViolationError,
        ):
            await connection.execute(
                """
                INSERT INTO ai_tenant_capacity (
                    tenant_id,
                    max_active,
                    max_pending_admission,
                    max_outstanding
                )
                VALUES (
                    125,
                    5,
                    20,
                    25
                )
                """
            )

    finally:
        await connection.close()


async def test_cannot_delete_referenced_shard(
    migration_database,
):
    """Защищает shard, к которому привязаны tenants."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_tenant(
            connection,
            tenant_id=125,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
        )

        with pytest.raises(
            asyncpg.ForeignKeyViolationError,
        ):
            await connection.execute(
                """
                DELETE FROM ai_capacity_shard
                WHERE shard_id = 5
                """
            )

    finally:
        await connection.close()


async def test_shard_constraints_are_installed(
    migration_database,
):
    """Проверяет наличие всех ограничений в PostgreSQL."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        rows = await connection.fetch(
            """
            SELECT
                relation.relname AS table_name,
                constraint_data.conname AS constraint_name,
                constraint_data.convalidated AS validated
            FROM pg_constraint AS constraint_data

            JOIN pg_class AS relation
                ON relation.oid = constraint_data.conrelid

            JOIN pg_namespace AS namespace
                ON namespace.oid = relation.relnamespace

            WHERE namespace.nspname = 'public'
              AND constraint_data.contype = 'c'
              AND relation.relname IN (
                  'ai_capacity_shard',
                  'ai_capacity_topology'
              )
            """
        )

        actual = {row["constraint_name"]: row["validated"] for row in rows}

        expected = {
            "ck_ai_capacity_shard_shard_id_valid",
            "ck_ai_capacity_shard_counters_non_negative",
            "ck_ai_capacity_shard_limits_valid",
            "ck_ai_capacity_shard_active_limit",
            "ck_ai_capacity_shard_outstanding_limit",
            "ck_ai_capacity_topology_singleton_valid",
            "ck_ai_capacity_topology_shard_count_valid",
            "ck_ai_capacity_topology_limits_valid",
        }

        assert set(actual) == expected

        assert all(actual.values())

    finally:
        await connection.close()


async def test_shard_downgrade_preserves_tenant(
    migration_database,
):
    """Возвращает исходную схему без потери tenant settings."""
    await run_alembic(
        migration_database,
        "upgrade",
        D07_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_tenant(
            connection,
            tenant_id=125,
            admission_enabled=False,
            weight=3,
            virtual_runtime=Decimal("12.5"),
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
        )

        await run_alembic(
            migration_database,
            "downgrade",
            D07_REVISION,
        )

        await assert_legacy_schema_preserved(
            connection,
        )

        tenant = await connection.fetchrow(
            """
            SELECT *
            FROM ai_tenant_capacity
            WHERE tenant_id = 125
            """
        )

        assert tenant["admission_enabled"] is False

        assert tenant["weight"] == 3

        assert tenant["virtual_runtime"] == Decimal("12.5")

        await run_alembic(
            migration_database,
            "upgrade",
            V3_04_REVISION,
        )

        shard_id = await connection.fetchval(
            """
            SELECT shard_id
            FROM ai_tenant_capacity
            WHERE tenant_id = 125
            """
        )

        assert shard_id == 5

    finally:
        await connection.close()


async def test_downgrade_rejects_rebalanced_shards(
    migration_database,
):
    """Защищает изменённое распределение capacity при откате."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        async with connection.transaction():
            await connection.execute(
                """
                UPDATE ai_capacity_shard
                SET max_active = 20
                WHERE shard_id = 1
                """
            )

            await connection.execute(
                """
                UPDATE ai_capacity_shard
                SET max_active = 30
                WHERE shard_id = 5
                """
            )

        result = await run_alembic(
            migration_database,
            "downgrade",
            D07_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Unsafe downgrade: shard limits were rebalanced" in result.stderr

        revision = await connection.fetchval(
            """
            SELECT version_num
            FROM alembic_version
            """
        )

        assert revision == V3_04_REVISION

        value = await connection.fetchval(
            """
            SELECT max_active
            FROM ai_capacity_shard
            WHERE shard_id = 5
            """
        )

        assert value == 30

    finally:
        await connection.close()


async def test_shard_metadata_matches_database(
    migration_database,
):
    """Проверяет соответствие ORM Models актуальной схеме."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )
