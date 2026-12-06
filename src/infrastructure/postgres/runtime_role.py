from enum import StrEnum

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

PROTECTED_TABLES = (
    "ai_research_runs",
    "ai_tenant_capacity",
    "ai_run_leases",
    "ai_run_events",
    "ai_run_results",
    "ai_run_metrics",
    "ai_run_evidence",
    "ai_run_checkpoints",
    "ai_llm_operations",
)


class PostgresRuntimeRole(StrEnum):
    """Роли подключения процессов Control Plane."""

    API = "ai_api"

    EXECUTION = "ai_execution"

    MAINTENANCE = "ai_maintenance"

    @property
    def group_name(self) -> str:
        """Возвращает соответствующую группу привилегий."""
        return f"{self.value}_runtime"


class PostgresRuntimeRoleError(RuntimeError):
    """Ошибка конфигурации runtime-роли PostgreSQL."""


class PostgresRuntimeRoleVerifier:
    """Проверяет безопасность PostgreSQL-подключения."""

    @staticmethod
    async def verify(
        connection: AsyncConnection,
        role: PostgresRuntimeRole,
    ) -> None:
        """Проверяет identity и привилегии runtime-пользователя."""
        result = await connection.execute(
            text(
                """
                SELECT
                    session_user::TEXT AS session_role,
                    current_user::TEXT AS current_role,
                    current_setting('row_security') AS row_security,
                    r.rolsuper AS is_superuser,
                    r.rolcreatedb AS can_create_database,
                    r.rolcreaterole AS can_create_role,
                    r.rolreplication AS can_replicate,
                    r.rolbypassrls AS can_bypass_rls
                FROM pg_catalog.pg_roles AS r
                WHERE r.rolname = current_user
                """
            )
        )

        row = result.one()

        if row.session_role != role.value or row.current_role != role.value:
            raise PostgresRuntimeRoleError("Unexpected PostgreSQL runtime identity")

        if row.row_security != "on":
            raise PostgresRuntimeRoleError("PostgreSQL row security is disabled")

        if any(
            (
                row.is_superuser,
                row.can_create_database,
                row.can_create_role,
                row.can_replicate,
                row.can_bypass_rls,
            )
        ):
            raise PostgresRuntimeRoleError("Unsafe PostgreSQL runtime privileges")

        await PostgresRuntimeRoleVerifier._verify_membership(
            connection,
            role,
        )

        await PostgresRuntimeRoleVerifier._verify_ownership(
            connection,
        )

        await PostgresRuntimeRoleVerifier._verify_row_security(
            connection,
        )

    @staticmethod
    async def _verify_membership(
        connection: AsyncConnection,
        role: PostgresRuntimeRole,
    ) -> None:
        """Проверяет изоляцию привилегий runtime-групп."""
        result = await connection.execute(
            text(
                """
                SELECT
                    pg_has_role(
                        current_user,
                        :expected_group,
                        'USAGE'
                    ) AS expected_membership,

                    pg_has_role(
                        current_user,
                        'ai_schema_owner',
                        'MEMBER'
                    ) AS schema_owner_membership,

                    pg_has_role(
                        current_user,
                        'ai_migrator',
                        'MEMBER'
                    ) AS migrator_membership
                """
            ),
            {
                "expected_group": role.group_name,
            },
        )

        row = result.one()

        if not row.expected_membership:
            raise PostgresRuntimeRoleError(
                "Required runtime role membership is missing"
            )

        if row.schema_owner_membership or row.migrator_membership:
            raise PostgresRuntimeRoleError("Runtime role has privileged membership")

        for foreign_role in PostgresRuntimeRole:
            if foreign_role == role:
                continue

            result = await connection.execute(
                text(
                    """
                    SELECT pg_has_role(
                        current_user,
                        :foreign_group,
                        'MEMBER'
                    )
                    """
                ),
                {
                    "foreign_group": foreign_role.group_name,
                },
            )

            if result.scalar_one():
                raise PostgresRuntimeRoleError("Unexpected runtime group membership")

    @staticmethod
    async def _verify_ownership(
        connection: AsyncConnection,
    ) -> None:
        """Запрещает владение объектами защищённых схем."""
        result = await connection.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_class AS relation
                    JOIN pg_catalog.pg_namespace AS namespace
                        ON namespace.oid = relation.relnamespace
                    WHERE namespace.nspname IN (
                        'public',
                        'ai_security'
                    )
                    AND relation.relkind IN ('r', 'p')
                    AND pg_has_role(
                        current_user,
                        relation.relowner,
                        'USAGE'
                    )
                )
                OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_namespace AS namespace
                    WHERE namespace.nspname IN (
                        'public',
                        'ai_security'
                    )
                    AND pg_has_role(
                        current_user,
                        namespace.nspowner,
                        'USAGE'
                    )
                )
                OR EXISTS (
                    SELECT 1
                    FROM pg_catalog.pg_database AS database
                    WHERE database.datname = current_database()
                    AND pg_has_role(
                        current_user,
                        database.datdba,
                        'USAGE'
                    )
                )
                """
            )
        )

        if result.scalar_one():
            raise PostgresRuntimeRoleError(
                "Runtime role owns protected database objects"
            )

    @staticmethod
    async def _verify_row_security(
        connection: AsyncConnection,
    ) -> None:
        """Проверяет наличие обязательной защиты таблиц."""
        result = await connection.execute(
            text(
                """
                SELECT
                    c.relname,
                    c.relrowsecurity,
                    c.relforcerowsecurity
                FROM pg_catalog.pg_class AS c
                JOIN pg_catalog.pg_namespace AS n
                    ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relkind IN ('r', 'p')
                """
            )
        )

        tables = {
            row.relname: (
                row.relrowsecurity,
                row.relforcerowsecurity,
            )
            for row in result
        }

        for table in PROTECTED_TABLES:
            if tables.get(table) != (True, True):
                raise PostgresRuntimeRoleError(
                    "Required PostgreSQL RLS protection is missing"
                )
