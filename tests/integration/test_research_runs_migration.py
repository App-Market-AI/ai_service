import asyncio
import json
import os
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from tests.helpers.postgres_migrations import insert_run
from tests.integration.conftest import (
    V1_REVISION,
    V2_REVISION,
    connect_database,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_RESEARCH_MIGRATION_TESTS") != "1",
        reason="Research migration tests require test PostgreSQL",
    ),
]


ROOT_DIR = Path(__file__).resolve().parents[2]


@pytest_asyncio.fixture
async def migrated_database(migration_database):
    """Применяет миграции до целевой версии V2."""
    await run_alembic(
        migration_database,
        "upgrade",
        V2_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        yield connection

    finally:
        await connection.close()


async def test_clean_database_upgrade(migration_database):
    """Проверяет применение миграций на чистой БД."""
    await run_alembic(
        migration_database,
        "upgrade",
        V2_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == V2_REVISION

        columns = await connection.fetch(
            """
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_research_runs'
            """
        )

        columns_by_name = {row["column_name"]: row for row in columns}

        assert columns_by_name["tenant_id"]["data_type"] == "bigint"

        assert columns_by_name["user_id"]["data_type"] == "bigint"

        assert columns_by_name["user_id"]["is_nullable"] == "NO"

        assert columns_by_name["expires_at"]["data_type"] == "timestamp with time zone"

    finally:
        await connection.close()


async def test_upgrade_from_existing_revision(migration_database):
    """Проверяет обновление исходной схемы без пересоздания."""
    await run_alembic(
        migration_database,
        "upgrade",
        V1_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        table_oid_before = await connection.fetchval(
            """
            SELECT 'public.ai_research_runs'::regclass::oid
            """
        )

        tenant_type_before = await connection.fetchval(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_research_runs'
              AND column_name = 'tenant_id'
            """
        )

        assert tenant_type_before == "uuid"

        await run_alembic(
            migration_database,
            "upgrade",
            V2_REVISION,
        )

        table_oid_after = await connection.fetchval(
            """
            SELECT 'public.ai_research_runs'::regclass::oid
            """
        )

        tenant_type_after = await connection.fetchval(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_research_runs'
              AND column_name = 'tenant_id'
            """
        )

        assert table_oid_before == table_oid_after
        assert tenant_type_after == "bigint"

    finally:
        await connection.close()


async def test_downgrade_and_reupgrade(migration_database):
    """Проверяет обратимость изменения схемы на пустой БД."""
    await run_alembic(
        migration_database,
        "upgrade",
        V2_REVISION,
    )

    await run_alembic(
        migration_database,
        "downgrade",
        V1_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == V1_REVISION

        tenant_type = await connection.fetchval(
            """
            SELECT data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_research_runs'
              AND column_name = 'tenant_id'
            """
        )

        assert tenant_type == "uuid"

        user_column_exists = await connection.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'ai_research_runs'
                  AND column_name = 'user_id'
            )
            """
        )

        assert user_column_exists is False

        await run_alembic(
            migration_database,
            "upgrade",
            V2_REVISION,
        )

        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == V2_REVISION

        # Проверяем сохранение PostgreSQL ENUM.
        enum_values = await connection.fetch(
            """
            SELECT e.enumlabel
            FROM pg_enum e
            JOIN pg_type t
              ON t.oid = e.enumtypid
            WHERE t.typname = 'run_status'
            ORDER BY e.enumsortorder
            """
        )

        assert [row["enumlabel"] for row in enum_values] == [
            "accepted",
            "running",
            "succeeded",
            "failed",
            "cancelled",
        ]

    finally:
        await connection.close()


async def test_alembic_metadata_matches_database(
    migration_database,
):
    """Проверяет согласованность ORM и миграций."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )


async def test_nonempty_v1_requires_identity_mapping(
    migration_database,
):
    """Проверяет сохранение старых данных при отказе upgrade."""
    await run_alembic(
        migration_database,
        "upgrade",
        V1_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        old_tenant_id = uuid4()

        run_id = await connection.fetchval(
            """
            INSERT INTO ai_research_runs (
                tenant_id,
                request_id,
                payload_hash,
                request,
                identity_snapshot,
                deadline_at,
                budget_limit_usd
            )
            VALUES (
                $1,
                $2,
                $3,
                '{}'::jsonb,
                '{}'::jsonb,
                now() + interval '120 seconds',
                0.05
            )
            RETURNING run_id
            """,
            old_tenant_id,
            uuid4(),
            b"a" * 32,
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            V2_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Identity migration requires explicit mapping" in result.stderr

        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == V1_REVISION

        saved_tenant_id = await connection.fetchval(
            """
            SELECT tenant_id
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        assert saved_tenant_id == old_tenant_id

    finally:
        await connection.close()


async def test_nonempty_v2_blocks_unsafe_downgrade(
    migration_database,
):
    """Проверяет запрет потери данных при rollback."""
    await run_alembic(
        migration_database,
        "upgrade",
        V2_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await insert_run(
            connection,
        )

        result = await run_alembic(
            migration_database,
            "downgrade",
            V1_REVISION,
            check=False,
        )

        assert result.returncode != 0

        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == V2_REVISION

        saved_tenant_id = await connection.fetchval(
            """
            SELECT tenant_id
            FROM ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        assert saved_tenant_id == 125

    finally:
        await connection.close()


async def test_unique_tenant_request_id(
    migrated_database,
):
    """Проверяет уникальность request_id внутри tenant."""
    request_id = uuid4()

    await insert_run(
        migrated_database,
        tenant_id=125,
        user_id=408,
        request_id=request_id,
    )

    with pytest.raises(
        asyncpg.UniqueViolationError,
    ) as exc:
        await insert_run(
            migrated_database,
            tenant_id=125,
            user_id=999,
            request_id=request_id,
        )

    assert exc.value.sqlstate == "23505"


async def test_request_id_can_repeat_across_tenants(
    migrated_database,
):
    """Проверяет независимость idempotency keys разных tenants."""
    request_id = uuid4()

    first_run_id = await insert_run(
        migrated_database,
        tenant_id=125,
        request_id=request_id,
    )

    second_run_id = await insert_run(
        migrated_database,
        tenant_id=126,
        request_id=request_id,
    )

    assert first_run_id != second_run_id


async def test_concurrent_unique_constraint(
    migration_database,
):
    """Проверяет уникальность при конкурентных INSERT."""
    await run_alembic(
        migration_database,
        "upgrade",
        V2_REVISION,
    )

    request_id = uuid4()

    async def insert():
        connection = await connect_database(
            migration_database,
        )

        try:
            return await insert_run(
                connection,
                request_id=request_id,
            )

        except asyncpg.UniqueViolationError as exc:
            return exc

        finally:
            await connection.close()

    results = await asyncio.gather(*(insert() for _ in range(10)))

    successful = [result for result in results if not isinstance(result, Exception)]

    conflicts = [
        result
        for result in results
        if isinstance(
            result,
            asyncpg.UniqueViolationError,
        )
    ]

    assert len(successful) == 1
    assert len(conflicts) == 9

    connection = await connect_database(
        migration_database,
    )

    try:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM ai_research_runs
            WHERE tenant_id = 125
              AND request_id = $1
            """,
            request_id,
        )

        assert count == 1

    finally:
        await connection.close()


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (0, 408),
        (-1, 408),
        (125, 0),
        (125, -1),
    ],
)
async def test_invalid_identity_constraint(
    migrated_database,
    tenant_id,
    user_id,
):
    """Проверяет защиту от некорректных BIGINT identity."""
    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_run(
            migrated_database,
            tenant_id=tenant_id,
            user_id=user_id,
        )

    assert exc.value.sqlstate == "23514"

    assert exc.value.constraint_name == ("ck_ai_research_runs_identity_positive")


@pytest.mark.parametrize(
    "payload_hash",
    [
        b"",
        b"a",
        b"a" * 31,
        b"a" * 33,
    ],
)
async def test_invalid_hash_constraint(
    migrated_database,
    payload_hash,
):
    """Проверяет бинарную длину SHA-256."""
    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_run(
            migrated_database,
            payload_hash=payload_hash,
        )

    assert exc.value.constraint_name == ("ck_ai_research_runs_payload_hash_length")


@pytest.mark.parametrize(
    ("assignments", "constraint_name"),
    [
        (
            "attempt = -1",
            "counters_valid",
        ),
        (
            "fence = 1",
            "counters_valid",
        ),
        (
            "event_seq = -1",
            "counters_valid",
        ),
        (
            "worker_id = 'worker-01'",
            "lease_consistency",
        ),
        (
            "status = 'running'",
            "lease_consistency",
        ),
        (
            "cancel_requested = true",
            "cancel_consistency",
        ),
        (
            "result_kind = 'full'",
            "result_consistency",
        ),
        (
            "error_code = 'internal_error'",
            "result_consistency",
        ),
        (
            "finished_at = now()",
            "terminal_timestamps",
        ),
        (
            "deadline_at = created_at",
            "timestamps_valid",
        ),
        (
            "payload_schema_version = 0",
            "versions_valid",
        ),
        (
            "graph_version = ''",
            "versions_valid",
        ),
        (
            "effective_limits = '[]'::jsonb",
            "json_objects",
        ),
        (
            "budget_spent_usd = -0.01",
            "money_non_negative",
        ),
        (
            "budget_spent_usd = 'NaN'::numeric, budget_overrun = true",
            "money_non_negative",
        ),
        (
            "tokens_in = -1",
            "resources_non_negative",
        ),
        (
            "usage_version = 0",
            "resources_non_negative",
        ),
        (
            "budget_reserved_usd = 0.06",
            "budget_consistency",
        ),
        (
            "tokens_reserved = 50001",
            "budget_consistency",
        ),
        (
            "llm_calls = 11",
            "budget_consistency",
        ),
        (
            "tool_calls = 21",
            "budget_consistency",
        ),
    ],
)
async def test_research_check_constraints(
    migrated_database,
    assignments,
    constraint_name,
):
    """Проверяет инварианты Research Registry на уровне SQL."""
    run_id = await insert_run(
        migrated_database,
    )

    # assignments берётся только из фиксированного
    # набора тестовых параметров выше.
    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await migrated_database.execute(
            f"""
            UPDATE ai_research_runs
            SET {assignments}
            WHERE run_id = $1
            """,
            run_id,
        )

    assert exc.value.sqlstate == "23514"

    assert exc.value.constraint_name == (f"ck_ai_research_runs_{constraint_name}")


async def test_valid_running_snapshot(
    migrated_database,
):
    """Проверяет сохранение корректного RUNNING snapshot."""
    run_id = await insert_run(
        migrated_database,
    )

    await migrated_database.execute(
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
        run_id,
    )

    row = await migrated_database.fetchrow(
        """
        SELECT status, attempt, fence, worker_id
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert row["status"] == "running"
    assert row["attempt"] == 1
    assert row["fence"] == 1
    assert row["worker_id"] == "worker-01"


async def test_valid_terminal_snapshot(
    migrated_database,
):
    """Проверяет сохранение терминального состояния."""
    run_id = await insert_run(
        migrated_database,
    )

    await migrated_database.execute(
        """
        UPDATE ai_research_runs
        SET
            status = 'cancelled',
            cancel_requested = true,
            cancel_requested_at = now(),
            finished_at = now(),
            expires_at = now() + interval '30 days'
        WHERE run_id = $1
        """,
        run_id,
    )

    row = await migrated_database.fetchrow(
        """
        SELECT
            status,
            finished_at,
            expires_at,
            worker_id,
            lease_until
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert row["status"] == "cancelled"

    assert row["finished_at"] is not None
    assert row["expires_at"] is not None

    assert row["worker_id"] is None
    assert row["lease_until"] is None


async def test_budget_decimal_precision(
    migrated_database,
):
    """Проверяет хранение девяти дробных знаков."""
    run_id = await insert_run(
        migrated_database,
        budget_limit_usd=Decimal("0.000123456"),
    )

    saved = await migrated_database.fetchval(
        """
        SELECT budget_limit_usd
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert isinstance(saved, Decimal)

    assert saved == Decimal("0.000123456")


async def test_unknown_reservation_budget_constraint(
    migrated_database,
):
    """Проверяет учёт unknown reservation в общем бюджете."""
    run_id = await insert_run(
        migrated_database,
    )

    await migrated_database.execute(
        """
        UPDATE ai_research_runs
        SET
            budget_spent_usd = 0.012,
            budget_reserved_usd = 0.008,
            budget_unknown_usd = 0.010
        WHERE run_id = $1
        """,
        run_id,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ):
        await migrated_database.execute(
            """
            UPDATE ai_research_runs
            SET budget_reserved_usd = 0.029
            WHERE run_id = $1
            """,
            run_id,
        )


async def test_actual_overrun_can_be_persisted(
    migrated_database,
):
    """Проверяет сохранение фактического превышения бюджета."""
    run_id = await insert_run(
        migrated_database,
    )

    await migrated_database.execute(
        """
        UPDATE ai_research_runs
        SET
            budget_spent_usd = 0.06,
            budget_overrun = true
        WHERE run_id = $1
        """,
        run_id,
    )

    row = await migrated_database.fetchrow(
        """
        SELECT budget_spent_usd, budget_overrun
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert row["budget_spent_usd"] == Decimal("0.06")

    assert row["budget_overrun"] is True


def collect_plan_indexes(plan: dict) -> set[str]:
    """Рекурсивно собирает имена использованных индексов."""
    indexes = set()

    if "Index Name" in plan:
        indexes.add(plan["Index Name"])

    for child in plan.get("Plans", []):
        indexes.update(collect_plan_indexes(child))

    return indexes


@pytest.mark.parametrize(
    ("query", "expected_index"),
    [
        (
            """
            SELECT run_id
            FROM ai_research_runs
            WHERE tenant_id = 125
              AND status = 'accepted'
              AND available_at <= now()
            ORDER BY available_at, created_at, run_id
            LIMIT 10
            """,
            "ai_runs_queue_idx",
        ),
        (
            """
            SELECT run_id
            FROM ai_research_runs
            WHERE status = 'running'
              AND lease_until <= now()
            ORDER BY lease_until, run_id
            LIMIT 100
            """,
            "ai_runs_lease_idx",
        ),
        (
            """
            SELECT run_id
            FROM ai_research_runs
            WHERE status IN ('accepted', 'running')
              AND deadline_at <= now()
            ORDER BY deadline_at, run_id
            LIMIT 100
            """,
            "ai_runs_deadline_idx",
        ),
        (
            """
            SELECT run_id
            FROM ai_research_runs
            WHERE status IN (
                'succeeded',
                'failed',
                'cancelled'
            )
              AND expires_at <= now()
            ORDER BY expires_at, run_id
            LIMIT 500
            """,
            "ai_runs_expiration_idx",
        ),
    ],
)
async def test_research_query_can_use_partial_index(
    migrated_database,
    query,
    expected_index,
):
    """Проверяет применимость partial index к рабочему запросу."""
    async with migrated_database.transaction():
        # Проверяем пригодность индекса, а не
        # естественный выбор плана на пустой таблице.
        await migrated_database.execute("SET LOCAL enable_seqscan = off")

        result = await migrated_database.fetchval(f"EXPLAIN (FORMAT JSON) {query}")

        execution_plan = json.loads(result)[0]["Plan"]

        indexes = collect_plan_indexes(
            execution_plan,
        )

        assert expected_index in indexes


async def test_existing_foreign_keys_are_preserved(
    migrated_database,
):
    """Проверяет сохранение внешних ключей дочерних таблиц."""
    rows = await migrated_database.fetch(
        """
        SELECT
            relation.relname AS child_table,
            constraint_data.conname AS constraint_name,
            constraint_data.confdeltype::text AS delete_action
        FROM pg_constraint AS constraint_data
        JOIN pg_class AS relation
          ON relation.oid = constraint_data.conrelid
        JOIN pg_namespace AS namespace
          ON namespace.oid = relation.relnamespace
        WHERE constraint_data.contype = 'f'
          AND constraint_data.confrelid =
              'public.ai_research_runs'::regclass
          AND namespace.nspname = 'public'
        """
    )

    expected_tables = {
        "ai_run_events",
        "ai_run_results",
        "ai_run_checkpoints",
        "ai_run_evidence",
        "ai_llm_operations",
    }

    actual_tables = {row["child_table"] for row in rows}

    assert expected_tables.issubset(actual_tables)

    for row in rows:
        if row["child_table"] in expected_tables:
            assert row["delete_action"] == "c", (
                f"Foreign key {row['constraint_name']} "
                f"has unexpected delete action: "
                f"{row['delete_action']!r}"
            )


async def test_existing_tables_are_preserved(
    migrated_database,
):
    """Проверяет сохранение первоначальной структуры Registry."""
    rows = await migrated_database.fetch(
        """
        SELECT tablename
        FROM pg_tables
        WHERE schemaname = 'public'
        """
    )

    tables = {row["tablename"] for row in rows}

    assert {
        "ai_research_runs",
        "ai_tenant_slots",
        "ai_run_events",
        "ai_run_results",
        "ai_run_checkpoints",
        "ai_run_evidence",
        "ai_llm_operations",
    }.issubset(tables)


async def test_all_research_constraints_are_installed(
    migrated_database,
):
    """Проверяет наличие всех ограничений в реальной БД."""
    rows = await migrated_database.fetch(
        """
        SELECT conname, convalidated
        FROM pg_constraint
        WHERE conrelid =
            'public.ai_research_runs'::regclass
          AND contype = 'c'
        """
    )

    actual_constraints = {row["conname"]: row["convalidated"] for row in rows}

    expected_constraints = {
        f"ck_ai_research_runs_{name}"
        for name in (
            "identity_positive",
            "payload_hash_length",
            "uuid_not_nil",
            "json_objects",
            "versions_valid",
            "counters_valid",
            "lease_consistency",
            "cancel_consistency",
            "terminal_timestamps",
            "result_consistency",
            "timestamps_valid",
            "money_non_negative",
            "resources_non_negative",
            "budget_consistency",
        )
    }

    missing_constraints = expected_constraints - actual_constraints.keys()

    assert not missing_constraints, f"Missing constraints: {missing_constraints}"

    assert all(actual_constraints[name] for name in expected_constraints)
