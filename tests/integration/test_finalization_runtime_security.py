import os

import pytest
from sqlalchemy import text

from src.infrastructure.postgres.finalization_security import (
    FINALIZATION_SECURITY_TRIGGERS,
    FinalizationSecurityVerifier,
)
from src.infrastructure.postgres.repositories.finalization_security_queries import (
    SECURITY_TRIGGER_QUERY,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
    PostgresRuntimeRoleError,
    PostgresRuntimeRoleVerifier,
)
from tests.integration import (
    test_transactional_finalization as fixtures,
)

finalization_database = fixtures.finalization_database

finalization_session_factory = fixtures.finalization_session_factory


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_FINALIZATION_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def test_finalization_runtime_role_is_secure(
    finalization_session_factory,
):
    """Проверяет реальное подключение роли финализации."""
    async with finalization_session_factory() as session:
        connection = await session.connection()

        await PostgresRuntimeRoleVerifier.verify(
            connection,
            PostgresRuntimeRole.FINALIZATION,
        )


async def test_finalization_security_has_no_violations(
    finalization_session_factory,
):
    """Подтверждает отсутствие нарушений runtime-безопасности."""
    async with finalization_session_factory() as session:
        connection = await session.connection()

        violations = await FinalizationSecurityVerifier.find_violations(
            connection,
        )

    assert violations == []


async def test_finalization_rejects_missing_column_grant(
    finalization_database,
    finalization_session_factory,
):
    """Обнаруживает отсутствие обязательной SELECT-привилегии."""
    _, admin, _, _ = finalization_database

    await admin.execute(
        """
        REVOKE SELECT (budget_overrun)
        ON public.ai_research_runs
        FROM ai_finalization
        """,
    )

    try:
        async with finalization_session_factory() as session:
            connection = await session.connection()

            with pytest.raises(
                PostgresRuntimeRoleError,
                match="budget_overrun",
            ):
                await PostgresRuntimeRoleVerifier.verify(
                    connection,
                    PostgresRuntimeRole.FINALIZATION,
                )

    finally:
        await admin.execute(
            """
            GRANT SELECT (budget_overrun)
            ON public.ai_research_runs
            TO ai_finalization
            """,
        )


async def test_finalization_rejects_extra_column_grant(
    finalization_database,
    finalization_session_factory,
):
    """Обнаруживает избыточную UPDATE-привилегию."""
    _, admin, _, _ = finalization_database

    await admin.execute(
        """
        GRANT UPDATE (budget_overrun)
        ON public.ai_research_runs
        TO ai_finalization
        """,
    )

    try:
        async with finalization_session_factory() as session:
            connection = await session.connection()

            with pytest.raises(
                PostgresRuntimeRoleError,
                match="Unexpected column privilege",
            ):
                await PostgresRuntimeRoleVerifier.verify(
                    connection,
                    PostgresRuntimeRole.FINALIZATION,
                )

    finally:
        await admin.execute(
            """
            REVOKE UPDATE (budget_overrun)
            ON public.ai_research_runs
            FROM ai_finalization
            """,
        )


async def test_finalization_rejects_disabled_security_trigger(
    finalization_database,
    finalization_session_factory,
):
    """Обнаруживает отключение защитного триггера Lease."""
    _, admin, _, _ = finalization_database

    await admin.execute(
        """
        ALTER TABLE public.ai_run_leases
        DISABLE TRIGGER ai_guard_finalization_lease_mutation
        """,
    )

    try:
        async with finalization_session_factory() as session:
            connection = await session.connection()

            with pytest.raises(
                PostgresRuntimeRoleError,
                match="Disabled security trigger",
            ):
                await PostgresRuntimeRoleVerifier.verify(
                    connection,
                    PostgresRuntimeRole.FINALIZATION,
                )

    finally:
        await admin.execute(
            """
            ALTER TABLE public.ai_run_leases
            ENABLE TRIGGER ai_guard_finalization_lease_mutation
            """,
        )


async def test_finalization_rejects_unexpected_rls_policy(
    finalization_database,
    finalization_session_factory,
):
    """Обнаруживает дополнительную разрешающую RLS Policy."""
    _, admin, _, _ = finalization_database

    await admin.execute(
        """
        CREATE POLICY test_unsafe_finalization_policy
        ON public.ai_research_runs
        FOR SELECT
        TO ai_finalization
        USING (TRUE)
        """,
    )

    try:
        async with finalization_session_factory() as session:
            connection = await session.connection()

            with pytest.raises(
                PostgresRuntimeRoleError,
                match="Unexpected finalization RLS policy",
            ):
                await PostgresRuntimeRoleVerifier.verify(
                    connection,
                    PostgresRuntimeRole.FINALIZATION,
                )

    finally:
        await admin.execute(
            """
            DROP POLICY IF EXISTS
                test_unsafe_finalization_policy
            ON public.ai_research_runs
            """,
        )


async def test_finalization_rejects_disabled_row_security(
    finalization_session_factory,
):
    """Запрещает runtime с отключённым row_security."""
    async with finalization_session_factory() as session, session.begin():
        await session.execute(
            text(
                "SET LOCAL row_security = off",
            ),
        )

        connection = await session.connection()

        with pytest.raises(
            PostgresRuntimeRoleError,
            match="row security is disabled",
        ):
            await PostgresRuntimeRoleVerifier.verify(
                connection,
                PostgresRuntimeRole.FINALIZATION,
            )


async def test_finalization_rejects_foreign_runtime_identity(
    finalization_session_factory,
):
    """Запрещает использование Finalization Pool как Claim Pool."""
    async with finalization_session_factory() as session:
        connection = await session.connection()

        with pytest.raises(
            PostgresRuntimeRoleError,
            match="Unexpected PostgreSQL runtime identity",
        ):
            await PostgresRuntimeRoleVerifier.verify(
                connection,
                PostgresRuntimeRole.CLAIM,
            )


async def test_finalization_trigger_state_is_text(
    finalization_session_factory,
):
    """Возвращает состояние PostgreSQL-триггера как строку."""
    async with finalization_session_factory() as session:
        connection = await session.connection()

        for table_name, trigger_name in FINALIZATION_SECURITY_TRIGGERS.items():
            result = await connection.execute(
                SECURITY_TRIGGER_QUERY,
                {
                    "table_name": table_name,
                    "trigger_name": trigger_name,
                },
            )

            row = result.mappings().one()

            assert isinstance(
                row["enabled"],
                str,
            )

            assert row["enabled"] in {
                "O",
                "A",
            }
