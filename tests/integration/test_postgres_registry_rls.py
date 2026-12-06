import os
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.helpers.postgres_migrations import (
    connect_database,
    insert_run,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_REGISTRY_RLS_TESTS") != "1",
        reason="PostgreSQL RLS requires isolated test database",
    ),
]


ROOT_DIR = Path(__file__).resolve().parents[2]

SCRIPTS_DIR = ROOT_DIR / "scripts" / "postgres"


@pytest_asyncio.fixture
async def rls_connection(migration_database):
    """Подготавливает изолированную БД с включённым RLS."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        for filename in (
            "create_roles.sql",
            "audit_roles.sql",
            "configure_object_permissions.sql",
            "configure_rls_context.sql",
            "configure_registry_rls.sql",
        ):
            script = (SCRIPTS_DIR / filename).read_text(
                encoding="utf-8",
            )

            try:
                await connection.execute(script)

            except asyncpg.PostgresError as exc:
                raise RuntimeError(
                    f"PostgreSQL provisioning failed: {filename}"
                ) from exc

        yield connection

    finally:
        await connection.close()


RUNTIME_ROLES = frozenset(
    {
        "ai_api",
        "ai_execution",
        "ai_maintenance",
        "ai_schema_owner",
    }
)


@asynccontextmanager
async def runtime_transaction(
    connection,
    *,
    role: str,
    tenant_id: int | None = None,
    user_id: int | None = None,
):
    """Выполняет тестовую транзакцию от имени заданной роли."""
    if role not in RUNTIME_ROLES:
        raise ValueError("Unsupported test database role")

    transaction = connection.transaction()

    await transaction.start()

    try:
        await connection.execute(f"SET LOCAL SESSION AUTHORIZATION {role}")

        if tenant_id is not None:
            await connection.execute(
                """
                SELECT set_config(
                    'app.tenant_id',
                    $1,
                    true
                )
                """,
                str(tenant_id),
            )

        if user_id is not None:
            await connection.execute(
                """
                SELECT set_config(
                    'app.user_id',
                    $1,
                    true
                )
                """,
                str(user_id),
            )

        yield connection

    finally:
        await transaction.rollback()


@pytest_asyncio.fixture
async def research_rows(rls_connection):
    """Создаёт исследования разных tenant и пользователей."""
    first = await insert_run(
        rls_connection,
        tenant_id=125,
        user_id=408,
    )

    second = await insert_run(
        rls_connection,
        tenant_id=125,
        user_id=409,
    )

    third = await insert_run(
        rls_connection,
        tenant_id=126,
        user_id=408,
    )

    return first, second, third


@pytest.mark.parametrize(
    "table_name",
    [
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
        "alembic_version",
    ],
)
async def test_database_object_owner(
    rls_connection,
    table_name,
):
    """Проверяет владельца объекта PostgreSQL."""
    owner = await rls_connection.fetchval(
        """
        SELECT pg_get_userbyid(relation.relowner)
        FROM pg_class AS relation
        JOIN pg_namespace AS namespace
            ON namespace.oid = relation.relnamespace
        WHERE namespace.nspname = 'public'
          AND relation.relname = $1
        """,
        table_name,
    )

    assert owner == "ai_schema_owner"


@pytest.mark.parametrize(
    "table_name",
    [
        "ai_research_runs",
        "ai_tenant_capacity",
    ],
)
async def test_registry_rls_is_enabled(
    rls_connection,
    table_name,
):
    """Проверяет ENABLE и FORCE Row-Level Security."""
    row = await rls_connection.fetchrow(
        """
        SELECT
            relation.relrowsecurity,
            relation.relforcerowsecurity
        FROM pg_class AS relation
        JOIN pg_namespace AS namespace
            ON namespace.oid = relation.relnamespace
        WHERE namespace.nspname = 'public'
          AND relation.relname = $1
        """,
        table_name,
    )

    assert row is not None

    assert row["relrowsecurity"] is True

    assert row["relforcerowsecurity"] is True


async def test_api_reads_only_owned_research(
    rls_connection,
    research_rows,
):
    """Возвращает только исследования текущего владельца."""
    first, _, _ = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT run_id
            FROM public.ai_research_runs
            """
        )

        assert {row["run_id"] for row in rows} == {first}


async def test_api_cannot_read_foreign_run_by_id(
    rls_connection,
    research_rows,
):
    """Скрывает чужое исследование даже при известном run_id."""
    _, second, third = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        for run_id in (second, third):
            row = await connection.fetchrow(
                """
                SELECT *
                FROM public.ai_research_runs
                WHERE run_id = $1
                """,
                run_id,
            )

            assert row is None


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (None, None),
        (125, None),
        (None, 408),
        (0, 408),
        (125, 0),
        (-1, 408),
        (125, -1),
    ],
)
async def test_api_requires_complete_security_context(
    rls_connection,
    research_rows,
    tenant_id,
    user_id,
):
    """Не возвращает исследования без корректного контекста."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=tenant_id,
        user_id=user_id,
    ) as connection:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM public.ai_research_runs
            """
        )

        assert count == 0


@pytest.mark.parametrize(
    "value",
    [
        "",
        "invalid",
        "125.5",
        "0",
        "-1",
        "9223372036854775808",
    ],
)
async def test_invalid_tenant_context_returns_null(
    rls_connection,
    value,
):
    """Безопасно обрабатывает некорректное значение tenant."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
    ) as connection:
        await connection.execute(
            """
            SELECT set_config(
                'app.tenant_id',
                $1,
                true
            )
            """,
            value,
        )

        result = await connection.fetchval(
            """
            SELECT ai_security.current_tenant_id()
            """
        )

        assert result is None


async def test_api_can_insert_owned_research(
    rls_connection,
):
    """Разрешает создание исследования текущего владельца."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        run_id = await insert_run(
            connection,
            tenant_id=125,
            user_id=408,
        )

        assert run_id is not None

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM public.ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        assert count == 1


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (126, 408),
        (125, 409),
        (126, 409),
    ],
)
async def test_api_cannot_insert_foreign_research(
    rls_connection,
    tenant_id,
    user_id,
):
    """Запрещает создание исследования другого владельца."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await insert_run(
                connection,
                tenant_id=tenant_id,
                user_id=user_id,
            )


async def test_api_can_request_owned_run_cancellation(
    rls_connection,
    research_rows,
):
    """Разрешает обновление cancellation state своего Run."""
    first, _, _ = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        result = await connection.execute(
            """
            UPDATE public.ai_research_runs
            SET
                cancel_requested = TRUE,
                cancel_requested_at = clock_timestamp()
            WHERE run_id = $1
            """,
            first,
        )

        assert result == "UPDATE 1"


async def test_api_cannot_update_foreign_run(
    rls_connection,
    research_rows,
):
    """Скрывает чужие строки при выполнении UPDATE."""
    _, second, third = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        for run_id in (second, third):
            result = await connection.execute(
                """
                UPDATE public.ai_research_runs
                SET
                    cancel_requested = TRUE,
                    cancel_requested_at = clock_timestamp()
                WHERE run_id = $1
                """,
                run_id,
            )

            assert result == "UPDATE 0"


@pytest.mark.parametrize(
    "assignment",
    [
        "tenant_id = 999",
        "user_id = 999",
        "fence = 10",
        "attempt = 10",
        "budget_limit_usd = 100",
        "graph_version = 'foreign-version'",
        "model_policy_version = 'foreign-version'",
    ],
)
async def test_api_cannot_modify_protected_columns(
    rls_connection,
    research_rows,
    assignment,
):
    """Запрещает API изменять защищённые атрибуты Run."""
    first, _, _ = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                f"""
                UPDATE public.ai_research_runs
                SET {assignment}
                WHERE run_id = $1
                """,
                first,
            )


async def test_api_cannot_delete_research(
    rls_connection,
    research_rows,
):
    """Запрещает прямое удаление ResearchRun через API."""
    first, _, _ = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                """
                DELETE FROM public.ai_research_runs
                WHERE run_id = $1
                """,
                first,
            )


async def test_execution_reads_current_tenant_only(
    rls_connection,
    research_rows,
):
    """Ограничивает исполнительные операции текущим tenant."""
    first, second, _ = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_execution",
        tenant_id=125,
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT run_id
            FROM public.ai_research_runs
            """
        )

        assert {row["run_id"] for row in rows} == {
            first,
            second,
        }


async def test_execution_requires_tenant_context(
    rls_connection,
    research_rows,
):
    """Запрещает исполнительные операции без tenant."""
    async with runtime_transaction(
        rls_connection,
        role="ai_execution",
    ) as connection:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM public.ai_research_runs
            """
        )

        assert count == 0


async def test_maintenance_has_explicit_cross_tenant_access(
    rls_connection,
    research_rows,
):
    """Разрешает межтенантное обслуживание через policy."""
    async with runtime_transaction(
        rls_connection,
        role="ai_maintenance",
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT run_id
            FROM public.ai_research_runs
            """
        )

        assert {row["run_id"] for row in rows} == set(research_rows)


async def test_force_rls_applies_to_schema_owner(
    rls_connection,
    research_rows,
):
    """Проверяет применение FORCE RLS к владельцу таблицы."""
    async with runtime_transaction(
        rls_connection,
        role="ai_schema_owner",
    ) as connection:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM public.ai_research_runs
            """
        )

        assert count == 0


@pytest_asyncio.fixture
async def tenant_capacity_rows(rls_connection):
    """Создаёт capacity rows разных tenant."""
    await rls_connection.execute(
        """
        INSERT INTO public.ai_tenant_capacity (
            tenant_id,
            shard_id,
            pending_runs,
            active_runs,
            max_active,
            max_pending_admission,
            max_outstanding
        )
        VALUES
            (125, 5, 0, 0, 5, 20, 25),
            (126, 6, 0, 0, 5, 20, 25)
        """
    )

    return (125, 126)


@pytest.mark.parametrize(
    "role",
    [
        "ai_api",
        "ai_execution",
    ],
)
async def test_tenant_capacity_isolated(
    rls_connection,
    tenant_capacity_rows,
    role,
):
    """Ограничивает доступ к capacity текущего tenant."""
    async with runtime_transaction(
        rls_connection,
        role=role,
        tenant_id=125,
        user_id=408,
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT tenant_id
            FROM public.ai_tenant_capacity
            """
        )

        assert {row["tenant_id"] for row in rows} == {125}


async def test_api_cannot_update_foreign_capacity(
    rls_connection,
    tenant_capacity_rows,
):
    """Запрещает изменение capacity другого tenant."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        result = await connection.execute(
            """
            UPDATE public.ai_tenant_capacity
            SET pending_runs = 1
            WHERE tenant_id = 126
            """
        )

        assert result == "UPDATE 0"


@pytest.mark.parametrize(
    "assignment",
    [
        "max_active = 100",
        "max_pending_admission = 100",
        "max_outstanding = 1000",
        "weight = 10",
        "admission_enabled = TRUE",
        "virtual_runtime = 0",
        "shard_id = 1",
    ],
)
async def test_api_cannot_modify_tenant_capacity_configuration(
    rls_connection,
    tenant_capacity_rows,
    assignment,
):
    """Запрещает API менять конфигурацию tenant capacity."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                f"""
                UPDATE public.ai_tenant_capacity
                SET {assignment}
                WHERE tenant_id = 125
                """
            )


@pytest.mark.parametrize(
    "assignment",
    [
        "max_active = 100",
        "max_pending_admission = 1000",
        "max_outstanding = 1200",
    ],
)
async def test_api_cannot_modify_shard_limits(
    rls_connection,
    assignment,
):
    """Запрещает API изменять глобальное распределение capacity."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                f"""
                UPDATE public.ai_capacity_shard
                SET {assignment}
                WHERE shard_id = 5
                """
            )


@pytest.mark.parametrize(
    "table_name",
    [
        "ai_run_leases",
        "ai_run_events",
        "ai_run_results",
        "ai_run_metrics",
        "ai_run_evidence",
        "ai_run_checkpoints",
        "ai_llm_operations",
    ],
)
async def test_api_cannot_read_unprotected_child_tables(
    rls_connection,
    table_name,
):
    """Запрещает чтение дочерних таблиц до подключения RLS."""
    async with runtime_transaction(
        rls_connection,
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


async def test_transaction_context_does_not_leak(
    rls_connection,
    research_rows,
):
    """Проверяет отсутствие tenant context после rollback."""
    first, second, _ = research_rows

    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT run_id
            FROM public.ai_research_runs
            """
        )

        assert {row["run_id"] for row in rows} == {first}

    # Повторно используем то же физическое соединение,
    # но не устанавливаем tenant context.
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
    ) as connection:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM public.ai_research_runs
            """
        )

        assert count == 0

        assert (
            await connection.fetchval(
                """
            SELECT ai_security.current_tenant_id()
            """
            )
            is None
        )

    # Следующая транзакция принадлежит другому пользователю.
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=409,
    ) as connection:
        rows = await connection.fetch(
            """
            SELECT run_id
            FROM public.ai_research_runs
            """
        )

        assert {row["run_id"] for row in rows} == {second}


async def test_api_cannot_disable_rls(
    rls_connection,
):
    """Запрещает runtime изменять конфигурацию RLS."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
        tenant_id=125,
        user_id=408,
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                """
                ALTER TABLE public.ai_research_runs
                DISABLE ROW LEVEL SECURITY
                """
            )


async def test_api_cannot_create_schema_objects(
    rls_connection,
):
    """Запрещает API создавать объекты в защищённой схеме."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                """
                CREATE TABLE public.unauthorized_table (
                    id INTEGER
                )
                """
            )


async def test_api_cannot_modify_migration_revision(
    rls_connection,
):
    """Запрещает runtime изменять историю миграций."""
    async with runtime_transaction(
        rls_connection,
        role="ai_api",
    ) as connection:
        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await connection.execute(
                """
                UPDATE public.alembic_version
                SET version_num = 'invalid'
                """
            )


async def test_security_schema_owner(
    rls_connection,
):
    """Проверяет владельца защищённой схемы."""
    owner = await rls_connection.fetchval(
        """
        SELECT pg_get_userbyid(nspowner)
        FROM pg_namespace
        WHERE nspname = 'ai_security'
        """
    )

    assert owner == "ai_schema_owner"


@pytest.mark.parametrize(
    "function_name",
    [
        "current_tenant_id",
        "current_user_id",
    ],
)
async def test_security_function_owner(
    rls_connection,
    function_name,
):
    """Проверяет владельца функций контекста безопасности."""
    owner = await rls_connection.fetchval(
        """
        SELECT pg_get_userbyid(p.proowner)
        FROM pg_proc AS p
        JOIN pg_namespace AS n
            ON n.oid = p.pronamespace
        WHERE n.nspname = 'ai_security'
          AND p.proname = $1
          AND p.pronargs = 0
        """,
        function_name,
    )

    assert owner == "ai_schema_owner"


@pytest.mark.parametrize(
    "role",
    [
        "ai_schema_owner",
        "ai_api",
        "ai_execution",
        "ai_maintenance",
    ],
)
async def test_database_schema_creation_not_granted(
    rls_connection,
    role,
):
    """Запрещает создание произвольных схем в тестовой БД."""
    can_create = await rls_connection.fetchval(
        """
        SELECT has_database_privilege(
            $1::text,
            current_database()::text,
            'CREATE'
        )
        """,
        role,
    )

    assert can_create is False
