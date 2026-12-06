import os
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.helpers.postgres_migrations import (
    connect_database,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_SECURITY_ROLE_TESTS") != "1",
        reason="PostgreSQL security roles require isolated test database",
    ),
]


ROOT_DIR = Path(__file__).resolve().parents[2]

SCRIPTS_DIR = ROOT_DIR / "scripts" / "postgres"

CREATE_ROLES_SQL = SCRIPTS_DIR / "create_roles.sql"

AUDIT_ROLES_SQL = SCRIPTS_DIR / "audit_roles.sql"


@pytest_asyncio.fixture
async def security_connection(
    migration_database,
):
    """Подготавливает роли в изолированном PostgreSQL."""
    connection = await connect_database(
        migration_database,
    )

    try:
        await connection.execute(
            CREATE_ROLES_SQL.read_text(
                encoding="utf-8",
            )
        )

        yield connection

    finally:
        await connection.close()


async def test_required_postgres_roles_exist(
    security_connection,
):
    """Проверяет наличие всех ролей AI Service."""
    rows = await security_connection.fetch(
        """
        SELECT rolname
        FROM pg_roles
        WHERE rolname IN (
            'ai_schema_owner',
            'ai_migrator',
            'ai_api_runtime',
            'ai_execution_runtime',
            'ai_maintenance_runtime',
            'ai_api',
            'ai_execution',
            'ai_maintenance'
        )
        """
    )

    roles = {row["rolname"] for row in rows}

    assert roles == {
        "ai_schema_owner",
        "ai_migrator",
        "ai_api_runtime",
        "ai_execution_runtime",
        "ai_maintenance_runtime",
        "ai_api",
        "ai_execution",
        "ai_maintenance",
    }


@pytest.mark.parametrize(
    "role",
    [
        "ai_schema_owner",
        "ai_migrator",
        "ai_api_runtime",
        "ai_execution_runtime",
        "ai_maintenance_runtime",
        "ai_api",
        "ai_execution",
        "ai_maintenance",
    ],
)
async def test_postgres_role_has_no_admin_privileges(
    security_connection,
    role,
):
    """Запрещает административные привилегии приложения."""
    row = await security_connection.fetchrow(
        """
        SELECT
            rolsuper,
            rolcreatedb,
            rolcreaterole,
            rolreplication,
            rolbypassrls
        FROM pg_roles
        WHERE rolname = $1
        """,
        role,
    )

    assert row is not None

    assert row["rolsuper"] is False

    assert row["rolcreatedb"] is False

    assert row["rolcreaterole"] is False

    assert row["rolreplication"] is False

    assert row["rolbypassrls"] is False


@pytest.mark.parametrize(
    ("role", "can_login"),
    [
        ("ai_schema_owner", False),
        ("ai_migrator", True),
        ("ai_api_runtime", False),
        ("ai_execution_runtime", False),
        ("ai_maintenance_runtime", False),
        ("ai_api", True),
        ("ai_execution", True),
        ("ai_maintenance", True),
    ],
)
async def test_postgres_role_login_permissions(
    security_connection,
    role,
    can_login,
):
    """Проверяет разделение login и group roles."""
    result = await security_connection.fetchval(
        """
        SELECT rolcanlogin
        FROM pg_roles
        WHERE rolname = $1
        """,
        role,
    )

    assert result is can_login


@pytest.mark.parametrize(
    ("member", "granted_role"),
    [
        ("ai_api", "ai_api_runtime"),
        ("ai_execution", "ai_execution_runtime"),
        ("ai_maintenance", "ai_maintenance_runtime"),
    ],
)
async def test_runtime_role_membership(
    security_connection,
    member,
    granted_role,
):
    """Проверяет корректное наследование runtime-привилегий."""
    row = await security_connection.fetchrow(
        """
        SELECT
            membership.admin_option,
            membership.inherit_option,
            membership.set_option
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted
            ON granted.oid = membership.roleid
        JOIN pg_roles AS member
            ON member.oid = membership.member
        WHERE granted.rolname = $1
          AND member.rolname = $2
        """,
        granted_role,
        member,
    )

    assert row is not None

    assert row["admin_option"] is False

    assert row["inherit_option"] is True

    assert row["set_option"] is False


async def test_migrator_requires_explicit_set_role(
    security_connection,
):
    """Требует явного переключения на владельца схемы."""
    row = await security_connection.fetchrow(
        """
        SELECT
            membership.admin_option,
            membership.inherit_option,
            membership.set_option
        FROM pg_auth_members AS membership
        JOIN pg_roles AS granted
            ON granted.oid = membership.roleid
        JOIN pg_roles AS member
            ON member.oid = membership.member
        WHERE granted.rolname = 'ai_schema_owner'
          AND member.rolname = 'ai_migrator'
        """
    )

    assert row is not None

    assert row["admin_option"] is False

    assert row["inherit_option"] is False

    assert row["set_option"] is True


@pytest.mark.parametrize(
    "role",
    [
        "ai_api",
        "ai_execution",
        "ai_maintenance",
    ],
)
async def test_runtime_cannot_become_schema_owner(
    security_connection,
    role,
):
    """Запрещает runtime получать роль владельца схемы."""
    transaction = security_connection.transaction()

    await transaction.start()

    try:
        await security_connection.execute(f"SET LOCAL SESSION AUTHORIZATION {role}")

        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await security_connection.execute("SET ROLE ai_schema_owner")

    finally:
        await transaction.rollback()


@pytest.mark.parametrize(
    ("member", "target"),
    [
        ("ai_api", "ai_execution_runtime"),
        ("ai_api", "ai_maintenance_runtime"),
        ("ai_execution", "ai_api_runtime"),
        ("ai_execution", "ai_maintenance_runtime"),
        ("ai_maintenance", "ai_api_runtime"),
        ("ai_maintenance", "ai_execution_runtime"),
    ],
)
async def test_runtime_cannot_assume_foreign_role(
    security_connection,
    member,
    target,
):
    """Запрещает переключение на привилегии другого процесса."""
    transaction = security_connection.transaction()

    await transaction.start()

    try:
        await security_connection.execute(f"SET LOCAL SESSION AUTHORIZATION {member}")

        with pytest.raises(
            asyncpg.InsufficientPrivilegeError,
        ):
            await security_connection.execute(f"SET ROLE {target}")

    finally:
        await transaction.rollback()


async def test_migrator_can_assume_schema_owner(
    security_connection,
):
    """Разрешает Migrator выполнять операции владельца."""
    transaction = security_connection.transaction()

    await transaction.start()

    try:
        await security_connection.execute("SET LOCAL SESSION AUTHORIZATION ai_migrator")

        await security_connection.execute("SET LOCAL ROLE ai_schema_owner")

        row = await security_connection.fetchrow(
            """
            SELECT
                session_user::TEXT AS session_identity,
                current_user::TEXT AS current_identity
            """
        )

        assert row["session_identity"] == "ai_migrator"

        assert row["current_identity"] == "ai_schema_owner"

    finally:
        await transaction.rollback()


async def test_postgres_security_role_audit(
    security_connection,
):
    """Проверяет безопасную конфигурацию ролей."""
    await security_connection.execute(
        AUDIT_ROLES_SQL.read_text(
            encoding="utf-8",
        )
    )


async def test_postgres_role_creation_is_idempotent(
    security_connection,
):
    """Разрешает повторное выполнение provisioning."""
    script = CREATE_ROLES_SQL.read_text(
        encoding="utf-8",
    )

    await security_connection.execute(script)

    await security_connection.execute(script)

    await security_connection.execute(
        AUDIT_ROLES_SQL.read_text(
            encoding="utf-8",
        )
    )


async def test_role_audit_rejects_bypass_rls(
    security_connection,
):
    """Обнаруживает возможность обхода Row-Level Security."""
    transaction = security_connection.transaction()

    await transaction.start()

    try:
        await security_connection.execute("ALTER ROLE ai_api BYPASSRLS")

        with pytest.raises(
            asyncpg.RaiseError,
            match="Unsafe AI Service roles",
        ):
            await security_connection.execute(
                AUDIT_ROLES_SQL.read_text(
                    encoding="utf-8",
                )
            )

    finally:
        await transaction.rollback()


async def test_role_audit_rejects_unexpected_membership(
    security_connection,
):
    """Обнаруживает получение посторонних привилегий."""
    transaction = security_connection.transaction()

    await transaction.start()

    try:
        await security_connection.execute("GRANT ai_schema_owner TO ai_api")

        with pytest.raises(
            asyncpg.RaiseError,
            match="Unexpected AI Service role membership",
        ):
            await security_connection.execute(
                AUDIT_ROLES_SQL.read_text(
                    encoding="utf-8",
                )
            )

    finally:
        await transaction.rollback()
