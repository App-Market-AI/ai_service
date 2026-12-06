import os

import asyncpg
import pytest
import pytest_asyncio

from tests.helpers.postgres_migrations import (
    connect_database,
    insert_run,
    run_alembic,
)
from tests.helpers.postgres_security import (
    SCRIPTS_DIR,
    configure_postgres_security,
    runtime_transaction,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_CHILD_RLS_TESTS") != "1",
        reason="Child table RLS requires isolated PostgreSQL",
    ),
]


CHILD_TABLES = (
    "ai_run_leases",
    "ai_run_events",
    "ai_run_results",
    "ai_run_metrics",
    "ai_run_evidence",
    "ai_run_checkpoints",
    "ai_llm_operations",
)


API_READABLE_TABLES = (
    "ai_run_leases",
    "ai_run_events",
    "ai_run_results",
    "ai_run_metrics",
    "ai_run_evidence",
)


API_RESTRICTED_TABLES = (
    "ai_run_checkpoints",
    "ai_llm_operations",
)


@pytest_asyncio.fixture
async def child_rls_connection(migration_database):
    """Подготавливает полностью защищённый Research Registry."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await configure_postgres_security(
            connection,
            include_child_tables=True,
        )

        yield connection

    finally:
        await connection.close()


async def insert_child_rows(
    connection,
    run_id,
):
    """Создаёт тестовые строки во всех дочерних таблицах."""
    for table_name in CHILD_TABLES:
        await connection.execute(
            CHILD_INSERT_STATEMENTS[table_name],
            run_id,
        )


@pytest_asyncio.fixture
async def child_research_rows(
    child_rls_connection,
):
    """Создаёт артефакты разных пользователей и tenant."""
    identities = (
        (125, 408),
        (125, 409),
        (126, 408),
    )

    run_ids = []

    async with child_rls_connection.transaction():
        for tenant_id, user_id in identities:
            run_id = await insert_run(
                child_rls_connection,
                tenant_id=tenant_id,
                user_id=user_id,
            )

            await insert_child_rows(
                child_rls_connection,
                run_id,
            )

            run_ids.append(run_id)

    return tuple(run_ids)


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_child_table_rls_enabled(
    child_rls_connection,
    table_name,
):
    """Проверяет обязательное применение RLS."""
    row = await child_rls_connection.fetchrow(
        """
        SELECT
            relrowsecurity,
            relforcerowsecurity
        FROM pg_class
        WHERE oid = to_regclass($1)
        """,
        f"public.{table_name}",
    )

    assert row is not None

    assert row["relrowsecurity"] is True

    assert row["relforcerowsecurity"] is True


@pytest.mark.parametrize(
    "table_name",
    API_READABLE_TABLES,
)
async def test_api_reads_only_owned_child_rows(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Возвращает только артефакты текущего пользователя."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        rows = await connection.fetch(
            f"""
            SELECT run_id
            FROM public.{table_name}
            """
        )

        assert {row["run_id"] for row in rows} == {first}


@pytest.mark.parametrize(
    "table_name",
    API_READABLE_TABLES,
)
async def test_api_cannot_read_foreign_child_rows(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Скрывает артефакты чужих исследований."""
    _, second, third = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        for run_id in (second, third):
            count = await connection.fetchval(
                f"""
                SELECT COUNT(*)
                FROM public.{table_name}
                WHERE run_id = $1
                """,
                run_id,
            )

            assert count == 0


@pytest.mark.parametrize(
    "table_name",
    API_RESTRICTED_TABLES,
)
async def test_api_cannot_read_internal_child_tables(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Запрещает API прямой доступ к внутренним артефактам."""
    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.fetch(
                f"""
                SELECT *
                FROM public.{table_name}
                """
            )


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_execution_reads_current_tenant_child_rows(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Ограничивает исполнительные операции текущим tenant."""
    first, second, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        rows = await connection.fetch(
            f"""
            SELECT run_id
            FROM public.{table_name}
            """
        )

        assert {row["run_id"] for row in rows} == {first, second}


@pytest.mark.parametrize(
    "table_name",
    API_READABLE_TABLES,
)
@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (None, None),
        (125, None),
        (None, 408),
    ],
)
async def test_api_child_tables_require_complete_context(
    child_rls_connection,
    child_research_rows,
    table_name,
    tenant_id,
    user_id,
):
    """Скрывает артефакты без полного Security Context."""
    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=tenant_id,
        user_id=user_id,
    ) as connection:
        count = await connection.fetchval(
            f"""
            SELECT COUNT(*)
            FROM public.{table_name}
            """
        )

        assert count == 0


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_execution_child_tables_require_tenant(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Запрещает доступ к артефактам без tenant context."""
    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
    ) as connection:
        count = await connection.fetchval(
            f"""
            SELECT COUNT(*)
            FROM public.{table_name}
            """
        )

        assert count == 0


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_maintenance_reads_cross_tenant_child_rows(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Разрешает межтенантное обслуживание артефактов."""
    async with runtime_transaction(
        child_rls_connection,
        role="ai_maintenance",
    ) as connection:
        rows = await connection.fetch(
            f"""
            SELECT run_id
            FROM public.{table_name}
            """
        )

        assert {row["run_id"] for row in rows} == set(child_research_rows)


CHILD_INSERT_STATEMENTS = {
    "ai_run_leases": """
        INSERT INTO ai_run_leases (
            run_id, worker_id, fence,
            lease_until, heartbeat_at
        )
        VALUES (
            $1, 'worker-01', 1,
            now() + interval '60 seconds', now()
        )
    """,
    "ai_run_events": """
        INSERT INTO ai_run_events (
            run_id, seq, type, payload
        )
        VALUES (
            $1, 1, 'run_started', '{}'::jsonb
        )
    """,
    "ai_run_results": """
        INSERT INTO ai_run_results (
            run_id, answer, usage
        )
        VALUES (
            $1, NULL, '{}'::jsonb
        )
    """,
    "ai_run_metrics": """
        INSERT INTO ai_run_metrics (
            run_id, metric_id, name, value_decimal,
            unit, app_id, source_rpc,
            data_version, observed_at
        )
        VALUES (
            $1, 'metric-01', 'average_rating', '4.5',
            'stars', 'com.spotify.music',
            'GetAppReviewSummary', 'version-1', now()
        )
    """,
    "ai_run_evidence": """
        INSERT INTO ai_run_evidence (
            run_id, app_id, review_id,
            version, score, snippet
        )
        VALUES (
            $1, 'com.spotify.music', 'review-01',
            'version-1', 0.95, 'Test review'
        )
    """,
    "ai_run_checkpoints": """
        INSERT INTO ai_run_checkpoints (
            run_id, node, state
        )
        VALUES (
            $1, 'supervisor', '{}'::jsonb
        )
    """,
    "ai_llm_operations": """
        INSERT INTO ai_llm_operations (
            run_id, operation_id, role, model,
            prompt_version, status, reserved_usd
        )
        VALUES (
            $1, 'operation-01', 'supervisor',
            'test-model', '1', 'reserved', 0.001
        )
    """,
}


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_execution_can_insert_owned_child_row(
    child_rls_connection,
    table_name,
):
    """Разрешает вставку артефакта текущего tenant."""
    run_id = await insert_run(
        child_rls_connection,
        tenant_id=125,
        user_id=408,
    )

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        await connection.execute(
            CHILD_INSERT_STATEMENTS[table_name],
            run_id,
        )

        count = await connection.fetchval(
            f"""
            SELECT COUNT(*)
            FROM public.{table_name}
            WHERE run_id = $1
            """,
            run_id,
        )

        assert count == 1


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_execution_cannot_insert_foreign_child_row(
    child_rls_connection,
    table_name,
):
    """Запрещает вставку артефакта другого tenant."""
    run_id = await insert_run(
        child_rls_connection,
        tenant_id=126,
        user_id=408,
    )

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                CHILD_INSERT_STATEMENTS[table_name],
                run_id,
            )


@pytest.mark.parametrize(
    "table_name",
    [
        "ai_run_events",
        "ai_run_results",
    ],
)
@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (125, 408),
        (125, 409),
        (126, 408),
    ],
)
async def test_api_child_insert_respects_owner(
    child_rls_connection,
    table_name,
    tenant_id,
    user_id,
):
    """Проверяет принадлежность создаваемого артефакта."""
    run_id = await insert_run(
        child_rls_connection,
        tenant_id=tenant_id,
        user_id=user_id,
    )

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        statement = CHILD_INSERT_STATEMENTS[table_name]

        if (tenant_id, user_id) == (125, 408):
            result = await connection.execute(
                statement,
                run_id,
            )

            assert result == "INSERT 0 1"

        else:
            with pytest.raises(
                asyncpg.InsufficientPrivilegeError,
            ):
                await connection.execute(
                    statement,
                    run_id,
                )


async def test_api_cannot_create_worker_lease(
    child_rls_connection,
):
    """Запрещает создание Worker Lease через Public API."""
    run_id = await insert_run(
        child_rls_connection,
        tenant_id=125,
        user_id=408,
    )

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                CHILD_INSERT_STATEMENTS["ai_run_leases"],
                run_id,
            )


async def test_api_cannot_extend_worker_lease(
    child_rls_connection,
    child_research_rows,
):
    """Запрещает API управлять сроком владения Worker."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                """
                UPDATE ai_run_leases
                SET lease_until =
                    lease_until + interval '10 seconds'
                WHERE run_id = $1
                """,
                first,
            )


async def test_execution_can_extend_owned_lease(
    child_rls_connection,
    child_research_rows,
):
    """Разрешает обновление Lease текущего tenant."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        result = await connection.execute(
            """
            UPDATE ai_run_leases
            SET lease_until =
                lease_until + interval '10 seconds'
            WHERE run_id = $1
            """,
            first,
        )

        assert result == "UPDATE 1"


async def test_execution_cannot_extend_foreign_lease(
    child_rls_connection,
    child_research_rows,
):
    """Скрывает Lease другого tenant при UPDATE."""
    _, _, third = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        result = await connection.execute(
            """
            UPDATE ai_run_leases
            SET lease_until =
                lease_until + interval '10 seconds'
            WHERE run_id = $1
            """,
            third,
        )

        assert result == "UPDATE 0"


@pytest.mark.parametrize(
    "assignment",
    [
        "worker_id = 'foreign-worker'",
        "fence = 999",
    ],
)
async def test_execution_cannot_replace_lease_owner(
    child_rls_connection,
    child_research_rows,
    assignment,
):
    """Запрещает изменение существующего владельца Lease."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                f"""
                UPDATE ai_run_leases
                SET {assignment}
                WHERE run_id = $1
                """,
                first,
            )


@pytest.mark.parametrize(
    "role",
    [
        "ai_api",
        "ai_execution",
        "ai_maintenance",
    ],
)
@pytest.mark.parametrize(
    "statement",
    [
        """
        UPDATE ai_run_events
        SET payload = '{"modified":true}'::jsonb
        WHERE run_id = $1
        """,
        """
        DELETE FROM ai_run_events
        WHERE run_id = $1
        """,
    ],
)
async def test_run_events_are_append_only(
    child_rls_connection,
    child_research_rows,
    role,
    statement,
):
    """Запрещает изменение и удаление существующих событий."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role=role,
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                statement,
                first,
            )


@pytest.mark.parametrize(
    "assignment",
    [
        "operation_id = 'another-operation'",
        "role = 'another-role'",
        "model = 'another-model'",
        "prompt_version = '999'",
        "reserved_usd = 0",
    ],
)
async def test_llm_operation_identity_is_protected(
    child_rls_connection,
    child_research_rows,
    assignment,
):
    """Запрещает изменение исходных атрибутов LLM-операции."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                f"""
                UPDATE ai_llm_operations
                SET {assignment}
                WHERE run_id = $1
                """,
                first,
            )


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_child_row_cannot_change_parent(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Запрещает перенос артефакта в другое исследование."""
    first, _, third = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                f"""
                UPDATE public.{table_name}
                SET run_id = $2
                WHERE run_id = $1
                """,
                first,
                third,
            )


@pytest.mark.parametrize(
    "table_name",
    CHILD_TABLES,
)
async def test_child_force_rls_applies_to_owner(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Применяет FORCE RLS к владельцу дочерней таблицы."""
    async with runtime_transaction(
        child_rls_connection,
        role="ai_schema_owner",
    ) as connection:
        count = await connection.fetchval(
            f"""
            SELECT COUNT(*)
            FROM public.{table_name}
            """
        )

        assert count == 0


async def test_maintenance_cascade_deletes_child_rows(
    child_rls_connection,
    child_research_rows,
):
    """Удаляет дочерние строки при удалении ResearchRun."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_maintenance",
    ) as connection:
        result = await connection.execute(
            """
            DELETE FROM ai_research_runs
            WHERE run_id = $1
            """,
            first,
        )

        assert result == "DELETE 1"

        for table_name in CHILD_TABLES:
            count = await connection.fetchval(
                f"""
                SELECT COUNT(*)
                FROM public.{table_name}
                WHERE run_id = $1
                """,
                first,
            )

            assert count == 0

    # После rollback проверяем физическое наличие строк.
    for table_name in CHILD_TABLES:
        count = await child_rls_connection.fetchval(
            f"""
            SELECT COUNT(*)
            FROM public.{table_name}
            WHERE run_id = $1
            """,
            first,
        )

        assert count == 1


async def test_cascade_physically_removes_child_rows(
    child_rls_connection,
    child_research_rows,
):
    """Проверяет физическое удаление дочерних записей."""
    first, _, _ = child_research_rows

    await child_rls_connection.execute(
        """
        DELETE FROM ai_research_runs
        WHERE run_id = $1
        """,
        first,
    )

    for table_name in CHILD_TABLES:
        count = await child_rls_connection.fetchval(
            f"""
            SELECT COUNT(*)
            FROM public.{table_name}
            WHERE run_id = $1
            """,
            first,
        )

        assert count == 0


async def test_api_research_join_respects_rls(
    child_rls_connection,
    child_research_rows,
):
    """Проверяет согласованную видимость Run, Lease и Result."""
    first, _, _ = child_research_rows

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT
                run.run_id,
                lease.worker_id,
                result.usage
            FROM ai_research_runs AS run
            LEFT JOIN ai_run_leases AS lease
                ON lease.run_id = run.run_id
            LEFT JOIN ai_run_results AS result
                ON result.run_id = run.run_id
            """
        )

        assert len(rows) == 1

        assert rows[0]["run_id"] == first

        assert rows[0]["worker_id"] == "worker-01"

        assert rows[0]["usage"] is not None


@pytest.mark.parametrize(
    "table_name",
    API_READABLE_TABLES,
)
async def test_child_context_does_not_leak(
    child_rls_connection,
    child_research_rows,
    table_name,
):
    """Изолирует контекст последовательных транзакций."""
    first, second, _ = child_research_rows

    statement = f"""
        SELECT run_id
        FROM public.{table_name}
    """

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        rows = await connection.fetch(statement)

        assert {row["run_id"] for row in rows} == {first}

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
    ) as connection:
        rows = await connection.fetch(statement)

        assert rows == []

    async with runtime_transaction(
        child_rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=409,
    ) as connection:
        rows = await connection.fetch(statement)

        assert {row["run_id"] for row in rows} == {second}


async def test_child_security_provisioning_is_idempotent(
    child_rls_connection,
):
    """Проверяет повторное применение security-скриптов."""
    await configure_postgres_security(
        child_rls_connection,
        include_child_tables=True,
    )

    policies = await child_rls_connection.fetch(
        """
        SELECT
            tablename,
            policyname
        FROM pg_policies
        WHERE schemaname = 'public'
          AND policyname IN (
              'child_api_policy',
              'child_execution_policy',
              'child_maintenance_policy'
          )
        """
    )

    assert len(policies) == 19


async def test_child_provisioning_rejects_unknown_policy(
    child_rls_connection,
):
    """Отклоняет неожиданную разрешающую RLS policy."""
    await child_rls_connection.execute(
        """
        CREATE POLICY unexpected_policy
        ON public.ai_run_events
        FOR SELECT
        TO ai_api_runtime
        USING (TRUE)
        """
    )

    script = (SCRIPTS_DIR / "configure_child_rls.sql").read_text(
        encoding="utf-8",
    )

    try:
        with pytest.raises(
            asyncpg.RaiseError,
            match="Unexpected RLS policy",
        ):
            await child_rls_connection.execute(
                script,
            )

    finally:
        # SQL-скрипт использует собственную транзакцию.
        # После ошибки необходимо откатить её.
        await child_rls_connection.execute("ROLLBACK")

        await child_rls_connection.execute(
            """
            DROP POLICY IF EXISTS unexpected_policy
            ON public.ai_run_events
            """
        )
