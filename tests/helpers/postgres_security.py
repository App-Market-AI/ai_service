from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg

ROOT_DIR = Path(__file__).resolve().parents[2]

SCRIPTS_DIR = ROOT_DIR / "scripts" / "postgres"


RUNTIME_ROLES = frozenset(
    {
        "ai_api",
        "ai_execution",
        "ai_maintenance",
        "ai_schema_owner",
        "ai_scheduler",
    }
)


REGISTRY_SECURITY_SCRIPTS = (
    "create_roles.sql",
    "audit_roles.sql",
    "configure_object_permissions.sql",
    "configure_rls_context.sql",
    "configure_registry_rls.sql",
)


CHILD_SECURITY_SCRIPTS = (
    *REGISTRY_SECURITY_SCRIPTS,
    "configure_child_rls.sql",
    "audit_roles.sql",
    "audit_rls.sql",
)


async def configure_scheduler_security(
    connection,
) -> None:
    """Применяет защиту PostgreSQL Scheduler."""
    await configure_postgres_security(
        connection,
        include_child_tables=True,
    )

    script = (SCRIPTS_DIR / "configure_scheduler_security.sql").read_text(
        encoding="utf-8",
    )

    try:
        await connection.execute(script)

    except asyncpg.PostgresError as exc:
        raise RuntimeError("PostgreSQL Scheduler provisioning failed") from exc


async def configure_postgres_security(
    connection,
    *,
    include_child_tables: bool = False,
) -> None:
    """Применяет скрипты безопасности PostgreSQL."""
    scripts = (
        CHILD_SECURITY_SCRIPTS if include_child_tables else REGISTRY_SECURITY_SCRIPTS
    )

    for filename in scripts:
        script = (SCRIPTS_DIR / filename).read_text(
            encoding="utf-8",
        )

        try:
            await connection.execute(script)

        except asyncpg.PostgresError as exc:
            raise RuntimeError(f"PostgreSQL provisioning failed: {filename}") from exc


@asynccontextmanager
async def runtime_transaction(
    connection,
    *,
    role: str,
    tenant_id: int | None = None,
    user_id: int | None = None,
):
    """Выполняет тестовую транзакцию от имени runtime-роли."""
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
