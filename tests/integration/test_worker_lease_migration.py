import os
from uuid import uuid4

import asyncpg
import pytest

from tests.helpers.postgres_migrations import (
    V3_05_REVISION,
    V3_08_REVISION,
    connect_database,
    insert_run,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_WORKER_LEASE_MIGRATION_TESTS") != "1",
        reason="Worker lease tests require isolated PostgreSQL",
    ),
]


async def create_running_research(
    connection,
    *,
    tenant_id: int = 125,
    expired: bool = False,
):
    """Создаёт работающий Run с legacy Worker Lease."""
    async with connection.transaction():
        run_id = await insert_run(
            connection,
            tenant_id=tenant_id,
        )

        await connection.execute(
            """
            UPDATE ai_research_runs
            SET
                status = 'running',
                attempt = 1,
                fence = 1,
                worker_id = 'worker-01',

                created_at = now() - interval '120 seconds',

                available_at = now() - interval '120 seconds',

                started_at = now() - interval '90 seconds',

                deadline_at = now() + interval '120 seconds',

                lease_until = CASE
                    WHEN $2 THEN
                        now() - interval '30 seconds'
                    ELSE
                        now() + interval '60 seconds'
                    END

            WHERE run_id = $1
            """,
            run_id,
            expired,
        )

        await connection.execute(
            """
            INSERT INTO ai_tenant_capacity (
                tenant_id,
                shard_id,
                pending_runs,
                active_runs,
                max_active,
                max_pending_admission,
                max_outstanding
            )
            VALUES ($1, $2, 0, 1, 5, 20, 25)
            ON CONFLICT (tenant_id)
            DO UPDATE SET
                active_runs =
                    ai_tenant_capacity.active_runs + 1
            """,
            tenant_id,
            tenant_id % 8,
        )

        await connection.execute(
            """
            UPDATE ai_capacity_shard
            SET active_runs = active_runs + 1
            WHERE shard_id = $1
            """,
            tenant_id % 8,
        )

    return run_id


async def test_worker_lease_migration_empty_registry(
    migration_database,
):
    """Создаёт Lease-таблицу в пустом registry."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_08_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        table = await connection.fetchval(
            """
            SELECT to_regclass(
                'public.ai_run_leases'
            )::text
            """
        )

        assert table == "ai_run_leases"

        count = await connection.fetchval("SELECT COUNT(*) FROM ai_run_leases")

        assert count == 0

    finally:
        await connection.close()


async def test_migration_preserves_running_lease(
    migration_database,
):
    """Сохраняет владельца, fence и срок Lease."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
        )

        before = await connection.fetchrow(
            """
            SELECT
                run_id,
                status,
                worker_id,
                fence,
                attempt,
                started_at,
                lease_until
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        lease = await connection.fetchrow(
            """
            SELECT *
            FROM ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        assert lease is not None

        assert lease["run_id"] == run_id

        assert lease["worker_id"] == before["worker_id"]

        assert lease["fence"] == before["fence"]

        assert lease["lease_until"] == before["lease_until"]

        assert lease["heartbeat_at"] == before["started_at"]

        after = await connection.fetchrow(
            """
            SELECT
                run_id,
                status,
                worker_id,
                fence,
                attempt,
                started_at,
                lease_until
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        assert after == before

    finally:
        await connection.close()


async def test_migration_preserves_expired_lease(
    migration_database,
):
    """Не продлевает просроченную Lease при миграции."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
            expired=True,
        )

        previous_expiration = await connection.fetchval(
            """
            SELECT lease_until
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        lease = await connection.fetchrow(
            """
            SELECT
                lease_until,
                fence,
                lease_until <= clock_timestamp()
                    AS expired
            FROM ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        assert lease["lease_until"] == previous_expiration

        assert lease["expired"] is True

        assert lease["fence"] == 1

        status = await connection.fetchval(
            """
            SELECT status
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        assert status == "running"

    finally:
        await connection.close()


async def test_accepted_research_has_no_lease(
    migration_database,
):
    """Не создаёт Worker Lease для ожидающего исследования."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await insert_run(
            connection,
            tenant_id=125,
        )

        await connection.execute(
            """
            INSERT INTO ai_tenant_capacity (
                tenant_id,
                shard_id,
                pending_runs,
                active_runs,
                max_active,
                max_pending_admission,
                max_outstanding
            )
            VALUES (125, 5, 1, 0, 5, 20, 25)
            """
        )

        await connection.execute(
            """
            UPDATE ai_capacity_shard
            SET pending_runs = 1
            WHERE shard_id = 5
            """
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        lease = await connection.fetchrow(
            """
            SELECT *
            FROM ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        assert lease is None

    finally:
        await connection.close()


@pytest.mark.parametrize(
    "assignment",
    [
        "fence = 0",
        "fence = -1",
        "worker_id = ''",
        "worker_id = '   '",
        "heartbeat_at = lease_until",
        "heartbeat_at = lease_until + interval '1 second'",
    ],
)
async def test_worker_lease_constraints(
    migration_database,
    assignment,
):
    """Проверяет ограничения целостности Worker Lease."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        with pytest.raises(
            asyncpg.CheckViolationError,
        ):
            await connection.execute(
                f"""
                UPDATE ai_run_leases
                SET {assignment}
                WHERE run_id = $1
                """,
                run_id,
            )

    finally:
        await connection.close()


async def test_research_cannot_have_multiple_leases(
    migration_database,
):
    """Запрещает создание двух Lease для одного исследования."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        with pytest.raises(
            asyncpg.UniqueViolationError,
        ):
            await connection.execute(
                """
                INSERT INTO ai_run_leases (
                    run_id,
                    worker_id,
                    fence,
                    lease_until,
                    heartbeat_at
                )
                VALUES (
                    $1,
                    'worker-02',
                    2,
                    now() + interval '30 seconds',
                    now()
                )
                """,
                run_id,
            )

    finally:
        await connection.close()


async def test_lease_requires_existing_research(
    migration_database,
):
    """Запрещает Lease без существующего ResearchRun."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_08_REVISION,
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
                INSERT INTO ai_run_leases (
                    run_id,
                    worker_id,
                    fence,
                    lease_until,
                    heartbeat_at
                )
                VALUES (
                    $1,
                    'worker-01',
                    1,
                    now() + interval '30 seconds',
                    now()
                )
                """,
                uuid4(),
            )

    finally:
        await connection.close()


async def test_lease_deleted_with_parent_research(
    migration_database,
):
    """Удаляет Lease вместе с родительским исследованием."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        await connection.execute(
            """
            DELETE FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        assert count == 0

    finally:
        await connection.close()


async def test_worker_lease_fillfactor(
    migration_database,
):
    """Проверяет физические настройки Lease-таблицы."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_08_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        options = await connection.fetchval(
            """
            SELECT relation.reloptions
            FROM pg_class AS relation
            JOIN pg_namespace AS namespace
                ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname = 'public'
              AND relation.relname = 'ai_run_leases'
            """
        )

        assert options is not None

        assert "fillfactor=70" in options

    finally:
        await connection.close()


async def test_worker_lease_expiration_index(
    migration_database,
):
    """Проверяет наличие индекса истечения Lease."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_08_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        index = await connection.fetchrow(
            """
            SELECT indexname, indexdef
            FROM pg_indexes
            WHERE schemaname = 'public'
              AND tablename = 'ai_run_leases'
              AND indexname = 'ai_run_leases_expiration_idx'
            """
        )

        assert index is not None

        assert "(lease_until, run_id)" in index["indexdef"]

    finally:
        await connection.close()


async def test_worker_lease_downgrade_preserves_research(
    migration_database,
):
    """Возвращает предыдущую схему без потери Worker Lease."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
        )

        before = await connection.fetchrow(
            """
            SELECT
                worker_id,
                fence,
                attempt,
                lease_until
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        await run_alembic(
            migration_database,
            "downgrade",
            V3_05_REVISION,
        )

        table = await connection.fetchval(
            """
            SELECT to_regclass(
                'public.ai_run_leases'
            )::text
            """
        )

        assert table is None

        after = await connection.fetchrow(
            """
            SELECT
                worker_id,
                fence,
                attempt,
                lease_until
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        assert before == after

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        lease = await connection.fetchrow(
            """
            SELECT *
            FROM ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        assert lease is not None

        assert lease["fence"] == before["fence"]

        assert lease["worker_id"] == before["worker_id"]

    finally:
        await connection.close()


async def test_downgrade_rejects_changed_heartbeat(
    migration_database,
):
    """Запрещает откат с потерей новых Heartbeat данных."""
    await run_alembic(
        migration_database,
        "upgrade",
        V3_05_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await create_running_research(
            connection,
        )

        await run_alembic(
            migration_database,
            "upgrade",
            V3_08_REVISION,
        )

        await connection.execute(
            """
            UPDATE ai_run_leases
            SET heartbeat_at =
                heartbeat_at + interval '1 second'
            WHERE run_id = $1
            """,
            run_id,
        )

        result = await run_alembic(
            migration_database,
            "downgrade",
            V3_05_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Unsafe downgrade: heartbeat data changed" in result.stderr

        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == V3_08_REVISION

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        assert count == 1

    finally:
        await connection.close()


async def test_worker_lease_metadata_matches_database(
    migration_database,
):
    """Проверяет соответствие ORM текущей PostgreSQL schema."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )
