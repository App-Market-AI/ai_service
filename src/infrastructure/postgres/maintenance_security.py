from typing import Final

from sqlalchemy.ext.asyncio import AsyncConnection

from src.infrastructure.postgres.repositories.finalization_security_queries import (
    COLUMN_PRIVILEGES_QUERY,
    FORBIDDEN_TABLE_ACCESS_QUERY,
    RELATION_SECURITY_QUERY,
    SCHEMA_PRIVILEGES_QUERY,
    SECURITY_TRIGGER_QUERY,
    TABLE_PRIVILEGE_QUERY,
)
from src.observability import get_logger

logger = get_logger(__name__)

MAINTENANCE_GUARD_TABLE: Final = "ai_maintenance_guard"

SCHEMA_OWNER: Final = "ai_schema_owner"


# Таблицы, которые должны быть защищены через FORCE RLS.
MAINTENANCE_RLS_TABLES: Final = (
    "ai_research_runs",
    "ai_tenant_capacity",
    "ai_run_leases",
    "ai_run_events",
    "ai_run_results",
)


# Обязательные разрешения Maintenance.
REQUIRED_TABLE_PRIVILEGES: Final = (
    ("ai_research_runs", "SELECT"),
    ("ai_tenant_capacity", "SELECT"),
    ("ai_capacity_shard", "SELECT"),
    ("ai_run_leases", "SELECT"),
    ("ai_run_leases", "DELETE"),
    ("ai_run_results", "SELECT"),
    ("ai_run_results", "INSERT"),
    ("ai_run_events", "SELECT"),
    ("ai_run_events", "INSERT"),
)


# Запрещённые разрешения Maintenance.
FORBIDDEN_TABLE_PRIVILEGES: Final = (
    ("ai_research_runs", "DELETE"),
    ("ai_research_runs", "TRUNCATE"),
    ("ai_research_runs", "TRIGGER"),
    ("ai_tenant_capacity", "DELETE"),
    ("ai_tenant_capacity", "TRUNCATE"),
    ("ai_capacity_shard", "DELETE"),
    ("ai_capacity_shard", "TRUNCATE"),
    ("ai_run_leases", "TRUNCATE"),
    ("ai_run_results", "DELETE"),
    ("ai_run_results", "TRUNCATE"),
    ("ai_run_events", "DELETE"),
    ("ai_run_events", "TRUNCATE"),
)


# Точный набор разрешённых для обновления колонок.
REQUIRED_UPDATE_COLUMNS: Final = {
    "ai_research_runs": frozenset(
        {
            "status",
            "result_kind",
            "error_code",
            "finished_at",
            "expires_at",
            "event_seq",
        },
    ),
    "ai_tenant_capacity": frozenset(
        {
            "pending_runs",
            "active_runs",
        },
    ),
    "ai_capacity_shard": frozenset(
        {
            "pending_runs",
            "active_runs",
        },
    ),
    "ai_run_leases": frozenset(),
    "ai_run_events": frozenset(),
    "ai_run_results": frozenset(),
}


# Обязательные защитные триггеры:
# таблица, имя триггера, SECURITY DEFINER, deferred.
REQUIRED_TRIGGERS: Final = (
    (
        "ai_research_runs",
        "ai_guard_maintenance_run_transition",
        False,
        False,
    ),
    (
        "ai_research_runs",
        "ai_register_maintenance_guard",
        True,
        False,
    ),
    (
        "ai_tenant_capacity",
        "ai_track_maintenance_tenant_release",
        True,
        False,
    ),
    (
        "ai_capacity_shard",
        "ai_track_maintenance_shard_release",
        True,
        False,
    ),
    (
        "ai_run_results",
        "ai_track_maintenance_result",
        True,
        False,
    ),
    (
        "ai_run_events",
        "ai_track_maintenance_event",
        True,
        False,
    ),
    (
        "ai_run_leases",
        "ai_track_maintenance_lease_delete",
        True,
        False,
    ),
    (
        MAINTENANCE_GUARD_TABLE,
        "ai_verify_maintenance_atomicity",
        True,
        True,
    ),
)


class MaintenanceSecurityVerifier:
    """Проверяет PostgreSQL-защиту терминальной обработки исследований."""

    @classmethod
    async def find_violations(
        cls,
        connection: AsyncConnection,
    ) -> tuple[str, ...]:
        """Возвращает обнаруженные нарушения Maintenance Security."""
        violations: list[str] = []

        await cls._verify_schema(
            connection,
            violations,
        )

        await cls._verify_guard_table(
            connection,
            violations,
        )

        await cls._verify_rls(
            connection,
            violations,
        )

        await cls._verify_table_privileges(
            connection,
            violations,
        )

        await cls._verify_column_privileges(
            connection,
            violations,
        )

        await cls._verify_triggers(
            connection,
            violations,
        )

        return tuple(violations)

    @staticmethod
    async def _verify_schema(
        connection: AsyncConnection,
        violations: list[str],
    ) -> None:
        """Проверяет разрешения PostgreSQL-схемы."""
        result = await connection.execute(
            SCHEMA_PRIVILEGES_QUERY,
        )

        row = result.mappings().one()

        if not row["can_use_public"]:
            violations.append(
                "Maintenance cannot use public schema",
            )

        if row["can_create_public"]:
            violations.append(
                "Maintenance can create objects in public schema",
            )

    @staticmethod
    async def _verify_guard_table(
        connection: AsyncConnection,
        violations: list[str],
    ) -> None:
        """Проверяет владельца и недоступность служебного Guard."""
        result = await connection.execute(
            RELATION_SECURITY_QUERY,
            {
                "table_name": MAINTENANCE_GUARD_TABLE,
            },
        )

        row = result.mappings().one_or_none()

        if row is None:
            violations.append(
                "Maintenance guard table is missing",
            )

            return

        if row["owner"] != SCHEMA_OWNER:
            violations.append(
                "Invalid maintenance guard table owner",
            )

        result = await connection.execute(
            FORBIDDEN_TABLE_ACCESS_QUERY,
            {
                "table_name": f"public.{MAINTENANCE_GUARD_TABLE}",
            },
        )

        if result.scalar_one():
            violations.append(
                "Maintenance has direct access to guard table",
            )

    @staticmethod
    async def _verify_rls(
        connection: AsyncConnection,
        violations: list[str],
    ) -> None:
        """Проверяет обязательную RLS-защиту таблиц."""
        for table_name in MAINTENANCE_RLS_TABLES:
            result = await connection.execute(
                RELATION_SECURITY_QUERY,
                {
                    "table_name": table_name,
                },
            )

            row = result.mappings().one_or_none()

            if row is None:
                violations.append(
                    f"Missing maintenance relation: {table_name}",
                )

                continue

            if row["owner"] != SCHEMA_OWNER:
                violations.append(
                    f"Invalid relation owner: {table_name}",
                )

            if not row["relrowsecurity"]:
                violations.append(
                    f"RLS is disabled: {table_name}",
                )

            if not row["relforcerowsecurity"]:
                violations.append(
                    f"FORCE RLS is disabled: {table_name}",
                )

    @staticmethod
    async def _verify_table_privileges(
        connection: AsyncConnection,
        violations: list[str],
    ) -> None:
        """Проверяет обязательные и запрещённые разрешения."""
        for table_name, privilege in REQUIRED_TABLE_PRIVILEGES:
            result = await connection.execute(
                TABLE_PRIVILEGE_QUERY,
                {
                    "table_name": f"public.{table_name}",
                    "privilege": privilege,
                },
            )

            if not result.scalar_one():
                violations.append(
                    f"Missing maintenance {privilege}: {table_name}",
                )

        for table_name, privilege in FORBIDDEN_TABLE_PRIVILEGES:
            result = await connection.execute(
                TABLE_PRIVILEGE_QUERY,
                {
                    "table_name": f"public.{table_name}",
                    "privilege": privilege,
                },
            )

            if result.scalar_one():
                violations.append(
                    f"Unexpected maintenance {privilege}: {table_name}",
                )

    @staticmethod
    async def _verify_column_privileges(
        connection: AsyncConnection,
        violations: list[str],
    ) -> None:
        """Проверяет точный набор разрешённых UPDATE-колонок."""
        for table_name, expected_columns in REQUIRED_UPDATE_COLUMNS.items():
            result = await connection.execute(
                COLUMN_PRIVILEGES_QUERY,
                {
                    "table_name": table_name,
                    "privilege": "UPDATE",
                },
            )

            actual_columns = {
                row["column_name"] for row in result.mappings() if row["granted"]
            }

            missing = expected_columns - actual_columns

            unexpected = actual_columns - expected_columns

            for column_name in sorted(missing):
                violations.append(
                    f"Missing maintenance UPDATE: {table_name}.{column_name}",
                )

            for column_name in sorted(unexpected):
                violations.append(
                    f"Unexpected maintenance UPDATE: {table_name}.{column_name}",
                )

    @staticmethod
    async def _verify_triggers(
        connection: AsyncConnection,
        violations: list[str],
    ) -> None:
        """Проверяет наличие и конфигурацию защитных триггеров."""
        for (
            table_name,
            trigger_name,
            security_definer,
            deferred,
        ) in REQUIRED_TRIGGERS:
            result = await connection.execute(
                SECURITY_TRIGGER_QUERY,
                {
                    "table_name": table_name,
                    "trigger_name": trigger_name,
                },
            )

            row = result.mappings().one_or_none()

            if row is None:
                violations.append(
                    f"Missing maintenance trigger: {trigger_name}",
                )

                continue

            if row["enabled"] not in ("O", "A"):
                logger.error(
                    "maintenance_security_trigger_disabled",
                    error_code="MAINTENANCE_TRIGGER_DISABLED",
                    reason=trigger_name,
                    success=False,
                )

                violations.append(
                    f"Disabled maintenance trigger: {trigger_name}",
                )

            if row["function_name"] != trigger_name:
                violations.append(
                    f"Invalid trigger function: {trigger_name}",
                )

            if row["function_schema"] != "public":
                violations.append(
                    f"Invalid trigger function schema: {trigger_name}",
                )

            if row["function_owner"] != SCHEMA_OWNER:
                violations.append(
                    f"Invalid trigger function owner: {trigger_name}",
                )

            if row["security_definer"] != security_definer:
                violations.append(
                    f"Invalid trigger security mode: {trigger_name}",
                )

            if row["deferrable"] != deferred:
                violations.append(
                    f"Invalid trigger deferrability: {trigger_name}",
                )

            if row["initially_deferred"] != deferred:
                violations.append(
                    f"Invalid initial trigger state: {trigger_name}",
                )
