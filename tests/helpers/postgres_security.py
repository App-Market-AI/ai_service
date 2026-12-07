from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg

ROOT_DIR = Path(__file__).resolve().parents[2]

SCRIPTS_DIR = ROOT_DIR / "scripts" / "postgres"


async def execute_security_script(
    connection: asyncpg.Connection,
    filename: str,
) -> None:
    """Выполняет SQL-скрипт безопасности PostgreSQL."""
    script = (SCRIPTS_DIR / filename).read_text(
        encoding="utf-8",
    )

    # Удаляем поддерживаемую служебную команду psql.
    script = "\n".join(
        line for line in script.splitlines() if line.strip() != r"\set ON_ERROR_STOP on"
    )

    try:
        await connection.execute(script)

    except asyncpg.PostgresError as exc:
        if connection.is_in_transaction():
            await connection.execute("ROLLBACK")

        raise RuntimeError(
            f"PostgreSQL provisioning failed: {filename}",
        ) from exc


RUNTIME_ROLES = frozenset(
    {
        "ai_api",
        "ai_claim",
        "ai_execution",
        "ai_maintenance",
        "ai_schema_owner",
        "ai_scheduler",
        "ai_finalization",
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


async def configure_claim_security(
    connection: asyncpg.Connection,
) -> None:
    """Применяет защиту Transactional Claim."""
    await configure_scheduler_security(
        connection,
    )

    await execute_security_script(
        connection,
        "configure_claim_security.sql",
    )


async def configure_scheduler_security(
    connection: asyncpg.Connection,
) -> None:
    """Применяет защиту PostgreSQL Scheduler."""
    await configure_postgres_security(
        connection,
        include_child_tables=True,
    )

    await execute_security_script(
        connection,
        "configure_scheduler_security.sql",
    )


async def configure_postgres_security(
    connection: asyncpg.Connection,
    *,
    include_child_tables: bool = False,
) -> None:
    """Применяет скрипты безопасности PostgreSQL."""
    scripts = (
        CHILD_SECURITY_SCRIPTS if include_child_tables else REGISTRY_SECURITY_SCRIPTS
    )

    for filename in scripts:
        await execute_security_script(
            connection,
            filename,
        )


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


async def configure_finalization_security(
    connection: asyncpg.Connection,
) -> None:
    """Настраивает PostgreSQL Security для финализации."""
    await configure_claim_security(
        connection,
    )

    await execute_security_script(
        connection,
        "configure_finalization_security.sql",
    )

    await execute_security_script(
        connection,
        "configure_finalization_atomicity.sql",
    )

    await execute_security_script(
        connection,
        "audit_finalization_security.sql",
    )


async def configure_maintenance_security(
    connection: asyncpg.Connection,
) -> None:
    """Настраивает PostgreSQL-защиту терминальной обработки исследований."""
    await execute_security_script(
        connection,
        "configure_maintenance_security.sql",
    )

    await execute_security_script(
        connection,
        "configure_maintenance_atomicity.sql",
    )

    await execute_security_script(
        connection,
        "configure_maintenance_permissions.sql",
    )

    await execute_security_script(
        connection,
        "audit_maintenance_security.sql",
    )
