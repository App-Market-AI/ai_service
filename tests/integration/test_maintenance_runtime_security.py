from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
)

from src.infrastructure.postgres.maintenance_security import (
    MaintenanceSecurityVerifier,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
    PostgresRuntimeRoleError,
    PostgresRuntimeRoleVerifier,
)
from tests.integration import (
    test_transactional_maintenance as fixtures,
)
from tests.integration.test_transactional_cancellation import (
    open_runtime_session_factory,
)

maintenance_database = fixtures.maintenance_database


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


@asynccontextmanager
async def open_verification_connection(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncConnection]:
    """Открывает соединение для проверки PostgreSQL Security."""
    async with factory() as session:
        connection = await session.connection()

        yield connection


async def find_maintenance_violations(
    *,
    database: str,
    password: str,
) -> tuple[str, ...]:
    """Выполняет проверку под настоящей Maintenance Role."""
    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        open_verification_connection(
            factory,
        ) as connection,
    ):
        return await MaintenanceSecurityVerifier.find_violations(
            connection,
        )


async def verify_runtime_role(
    *,
    database: str,
    password: str,
) -> None:
    """Выполняет полную проверку PostgreSQL Runtime Role."""
    async with (
        open_runtime_session_factory(
            database=database,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=password,
        ) as factory,
        open_verification_connection(
            factory,
        ) as connection,
    ):
        await PostgresRuntimeRoleVerifier.verify(
            connection,
            PostgresRuntimeRole.MAINTENANCE,
        )


async def test_maintenance_security_verifier_accepts_valid_configuration(
    maintenance_database,
):
    """Принимает корректно настроенную PostgreSQL Security."""
    database, _, password = maintenance_database

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert violations == ()

    await verify_runtime_role(
        database=database,
        password=password,
    )


@pytest.mark.parametrize(
    ("table_name", "trigger_name"),
    [
        (
            "ai_research_runs",
            "ai_guard_maintenance_run_transition",
        ),
        (
            "ai_maintenance_guard",
            "ai_verify_maintenance_atomicity",
        ),
    ],
)
async def test_maintenance_verifier_rejects_disabled_trigger(
    maintenance_database,
    table_name,
    trigger_name,
):
    """Отклоняет конфигурацию с отключённым защитным триггером."""
    database, admin, password = maintenance_database

    await admin.execute(
        f"""
        ALTER TABLE public.{table_name}
        DISABLE TRIGGER {trigger_name}
        """,
    )

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert f"Disabled maintenance trigger: {trigger_name}" in violations

    with pytest.raises(
        PostgresRuntimeRoleError,
        match="Maintenance security is invalid",
    ):
        await verify_runtime_role(
            database=database,
            password=password,
        )


async def test_maintenance_verifier_rejects_missing_trigger(
    maintenance_database,
):
    """Отклоняет конфигурацию без обязательного триггера."""
    database, admin, password = maintenance_database

    await admin.execute(
        """
        DROP TRIGGER ai_track_maintenance_lease_delete
        ON public.ai_run_leases
        """,
    )

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert (
        "Missing maintenance trigger: ai_track_maintenance_lease_delete" in violations
    )

    with pytest.raises(
        PostgresRuntimeRoleError,
        match="Maintenance security is invalid",
    ):
        await verify_runtime_role(
            database=database,
            password=password,
        )


async def test_maintenance_verifier_rejects_guard_access(
    maintenance_database,
):
    """Отклоняет прямой доступ Runtime Role к Guard Table."""
    database, admin, password = maintenance_database

    await admin.execute(
        """
        GRANT SELECT
        ON public.ai_maintenance_guard
        TO ai_maintenance_runtime
        """,
    )

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert "Maintenance has direct access to guard table" in violations

    with pytest.raises(
        PostgresRuntimeRoleError,
        match="Maintenance security is invalid",
    ):
        await verify_runtime_role(
            database=database,
            password=password,
        )


async def test_maintenance_verifier_rejects_unexpected_update(
    maintenance_database,
):
    """Отклоняет лишнее разрешение на изменение защищённой колонки."""
    database, admin, password = maintenance_database

    await admin.execute(
        """
        GRANT UPDATE (max_active)
        ON public.ai_tenant_capacity
        TO ai_maintenance_runtime
        """,
    )

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert "Unexpected maintenance UPDATE: ai_tenant_capacity.max_active" in violations

    with pytest.raises(
        PostgresRuntimeRoleError,
        match="Maintenance security is invalid",
    ):
        await verify_runtime_role(
            database=database,
            password=password,
        )


async def test_maintenance_verifier_rejects_research_delete(
    maintenance_database,
):
    """Отклоняет разрешение на удаление Research Registry."""
    database, admin, password = maintenance_database

    await admin.execute(
        """
        GRANT DELETE
        ON public.ai_research_runs
        TO ai_maintenance_runtime
        """,
    )

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert "Unexpected maintenance DELETE: ai_research_runs" in violations

    with pytest.raises(
        PostgresRuntimeRoleError,
        match="Maintenance security is invalid",
    ):
        await verify_runtime_role(
            database=database,
            password=password,
        )


async def test_maintenance_verifier_rejects_missing_permission(
    maintenance_database,
):
    """Отклоняет отсутствие необходимого разрешения."""
    database, admin, password = maintenance_database

    await admin.execute(
        """
        REVOKE DELETE
        ON public.ai_run_leases
        FROM ai_maintenance_runtime
        """,
    )

    violations = await find_maintenance_violations(
        database=database,
        password=password,
    )

    assert "Missing maintenance DELETE: ai_run_leases" in violations

    with pytest.raises(
        PostgresRuntimeRoleError,
        match="Maintenance security is invalid",
    ):
        await verify_runtime_role(
            database=database,
            password=password,
        )
