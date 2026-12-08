from enum import StrEnum

from sqlalchemy import (
    String,
    cast,
    func,
    literal_column,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnClause

from src.infrastructure.postgres.catalog import (
    PG_AUTH_MEMBERS,
    PG_CLASS,
    PG_DATABASE,
    PG_NAMESPACE,
    PG_ROLES,
)
from src.infrastructure.postgres.finalization_security import (
    FinalizationSecurityVerifier,
)
from src.infrastructure.postgres.maintenance_security import (
    MaintenanceSecurityVerifier,
)
from src.infrastructure.postgres.reclaim_security import (
    ReclaimSecurityVerifier,
)
from src.observability import get_logger

logger = get_logger(__name__)

CURRENT_USER: ColumnClause[str] = literal_column(
    "current_user",
    type_=String(),
)

SESSION_USER: ColumnClause[str] = literal_column(
    "session_user",
    type_=String(),
)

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
    """Определяет допустимые PostgreSQL runtime-роли."""

    API = "ai_api"
    EXECUTION = "ai_execution"
    MAINTENANCE = "ai_maintenance"
    CLAIM = "ai_claim"
    FINALIZATION = "ai_finalization"

    @property
    def group_name(self) -> str:
        """Возвращает имя группы наследуемой runtime-роли."""
        if self in {
            PostgresRuntimeRole.CLAIM,
            PostgresRuntimeRole.FINALIZATION,
        }:
            raise ValueError(
                f"{self.value} does not have a runtime group",
            )

        return f"{self.value}_runtime"


class PostgresRuntimeRoleError(RuntimeError):
    """Ошибка конфигурации runtime-роли PostgreSQL."""


class PostgresRuntimeRoleVerifier:
    """Проверяет безопасность PostgreSQL-подключения."""

    @staticmethod
    async def _verify_maintenance_security(
        connection: AsyncConnection,
    ) -> None:
        """Проверяет PostgreSQL-защиту Maintenance."""
        violations = await MaintenanceSecurityVerifier.find_violations(
            connection,
        )

        if not violations:
            return

        logger.error(
            "maintenance_security_verification_failed",
            error_code="MAINTENANCE_SECURITY_INVALID",
            count=len(violations),
            success=False,
        )

        raise PostgresRuntimeRoleError(
            "Maintenance security is invalid: " + "; ".join(violations),
        )

    @staticmethod
    async def _verify_claim_security(
        connection: AsyncConnection,
    ) -> None:
        """Проверяет обязательную защиту Claim Registry."""

        violations = await ReclaimSecurityVerifier.find_violations(
            connection,
        )

        if violations:
            raise PostgresRuntimeRoleError(
                "Claim Reclaim security is invalid: " + "; ".join(violations),
            )

        registry_is_protected = (
            select(PG_CLASS.c.oid)
            .select_from(
                PG_CLASS.join(
                    PG_NAMESPACE,
                    PG_NAMESPACE.c.oid == PG_CLASS.c.relnamespace,
                )
            )
            .where(
                PG_NAMESPACE.c.nspname == "public",
                PG_CLASS.c.relname == "ai_execution_commands",
                PG_CLASS.c.relrowsecurity.is_(True),
                PG_CLASS.c.relforcerowsecurity.is_(True),
                func.pg_get_userbyid(
                    PG_CLASS.c.relowner,
                )
                == "ai_schema_owner",
            )
            .exists()
        )

        result = await connection.execute(select(registry_is_protected))

        if not result.scalar_one():
            raise PostgresRuntimeRoleError("Claim Registry security is missing")

        forbidden_privileges = or_(
            func.has_table_privilege(
                CURRENT_USER,
                "public.ai_execution_commands",
                "DELETE",
            ),
            func.has_any_column_privilege(
                CURRENT_USER,
                "public.ai_llm_operations",
                "SELECT",
            ),
            func.has_any_column_privilege(
                CURRENT_USER,
                "public.ai_research_runs",
                "INSERT",
            ),
            func.has_column_privilege(
                CURRENT_USER,
                "public.ai_research_runs",
                "tenant_id",
                "UPDATE",
            ),
            func.has_column_privilege(
                CURRENT_USER,
                "public.ai_research_runs",
                "budget_limit_usd",
                "UPDATE",
            ),
            func.has_schema_privilege(
                CURRENT_USER,
                "public",
                "CREATE",
            ),
        )

        result = await connection.execute(select(forbidden_privileges))

        if result.scalar_one():
            raise PostgresRuntimeRoleError("Unexpected Claim database privileges")

    @staticmethod
    async def _verify_finalization_security(
        connection: AsyncConnection,
    ) -> None:
        """Проверяет PostgreSQL-защиту финализации."""
        violations = await FinalizationSecurityVerifier.find_violations(
            connection,
        )

        if violations:
            raise PostgresRuntimeRoleError(
                "Finalization security is invalid: " + "; ".join(violations),
            )

    @staticmethod
    async def verify(
        connection: AsyncConnection,
        role: PostgresRuntimeRole,
    ) -> None:
        """Проверяет identity и привилегии runtime-пользователя."""
        result = await connection.execute(
            select(
                cast(
                    SESSION_USER,
                    String,
                ).label("session_role"),
                cast(
                    CURRENT_USER,
                    String,
                ).label("current_role"),
                func.current_setting(
                    "row_security",
                ).label("row_security"),
                PG_ROLES.c.rolsuper.label("is_superuser"),
                PG_ROLES.c.rolcreatedb.label(
                    "can_create_database",
                ),
                PG_ROLES.c.rolcreaterole.label(
                    "can_create_role",
                ),
                PG_ROLES.c.rolreplication.label(
                    "can_replicate",
                ),
                PG_ROLES.c.rolbypassrls.label(
                    "can_bypass_rls",
                ),
            ).where(
                PG_ROLES.c.rolname == CURRENT_USER,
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

        if role == PostgresRuntimeRole.CLAIM:
            await PostgresRuntimeRoleVerifier._verify_claim_security(
                connection,
            )

        if role == PostgresRuntimeRole.FINALIZATION:
            await PostgresRuntimeRoleVerifier._verify_finalization_security(connection)

        if role == PostgresRuntimeRole.MAINTENANCE:
            await PostgresRuntimeRoleVerifier._verify_maintenance_security(connection)

    @staticmethod
    async def _verify_membership(
        connection: AsyncConnection,
        role: PostgresRuntimeRole,
    ) -> None:
        """Проверяет допустимые связи между PostgreSQL-ролями."""
        if role in {
            PostgresRuntimeRole.CLAIM,
            PostgresRuntimeRole.FINALIZATION,
        }:
            role_oid = (
                select(
                    PG_ROLES.c.oid,
                )
                .where(
                    PG_ROLES.c.rolname == CURRENT_USER,
                )
                .scalar_subquery()
            )

            statement = select(
                select(
                    PG_AUTH_MEMBERS.c.member,
                )
                .where(
                    or_(
                        PG_AUTH_MEMBERS.c.member == role_oid,
                        PG_AUTH_MEMBERS.c.roleid == role_oid,
                    )
                )
                .exists()
            )

            result = await connection.execute(statement)

            if result.scalar_one():
                raise PostgresRuntimeRoleError(
                    f"Unexpected direct runtime role membership: {role.value}",
                )

            return

        result = await connection.execute(
            select(
                func.pg_has_role(
                    CURRENT_USER,
                    role.group_name,
                    "USAGE",
                ).label("expected_membership"),
                func.pg_has_role(
                    CURRENT_USER,
                    "ai_schema_owner",
                    "MEMBER",
                ).label("schema_owner_membership"),
                func.pg_has_role(
                    CURRENT_USER,
                    "ai_migrator",
                    "MEMBER",
                ).label("migrator_membership"),
            )
        )

        row = result.mappings().one()

        if not row["expected_membership"]:
            raise PostgresRuntimeRoleError(
                "Required runtime role membership is missing"
            )

        if row["schema_owner_membership"]:
            raise PostgresRuntimeRoleError("Unexpected schema owner membership")

        if row["migrator_membership"]:
            raise PostgresRuntimeRoleError("Unexpected migrator membership")

        for foreign_role in PostgresRuntimeRole:
            if foreign_role in (
                role,
                PostgresRuntimeRole.CLAIM,
                PostgresRuntimeRole.FINALIZATION,
            ):
                continue

            result = await connection.execute(
                select(
                    func.pg_has_role(
                        CURRENT_USER,
                        foreign_role.group_name,
                        "MEMBER",
                    )
                )
            )

            if result.scalar_one():
                raise PostgresRuntimeRoleError(
                    "Unexpected foreign runtime role membership"
                )

    @staticmethod
    async def _verify_ownership(
        connection: AsyncConnection,
    ) -> None:
        """Запрещает владение объектами защищённых схем."""
        protected_schemas = (
            "public",
            "ai_security",
        )

        relation_ownership = (
            select(PG_CLASS.c.oid)
            .select_from(
                PG_CLASS.join(
                    PG_NAMESPACE,
                    PG_NAMESPACE.c.oid == PG_CLASS.c.relnamespace,
                )
            )
            .where(
                PG_NAMESPACE.c.nspname.in_(
                    protected_schemas,
                ),
                PG_CLASS.c.relkind.in_(
                    ("r", "p"),
                ),
                func.pg_has_role(
                    CURRENT_USER,
                    PG_CLASS.c.relowner,
                    "USAGE",
                ),
            )
            .exists()
        )

        schema_ownership = (
            select(PG_NAMESPACE.c.oid)
            .where(
                PG_NAMESPACE.c.nspname.in_(
                    protected_schemas,
                ),
                func.pg_has_role(
                    CURRENT_USER,
                    PG_NAMESPACE.c.nspowner,
                    "USAGE",
                ),
            )
            .exists()
        )

        database_ownership = (
            select(PG_DATABASE.c.oid)
            .where(
                PG_DATABASE.c.datname == func.current_database(),
                func.pg_has_role(
                    CURRENT_USER,
                    PG_DATABASE.c.datdba,
                    "USAGE",
                ),
            )
            .exists()
        )

        result = await connection.execute(
            select(
                or_(
                    relation_ownership,
                    schema_ownership,
                    database_ownership,
                ),
            )
        )

        if result.scalar_one():
            raise PostgresRuntimeRoleError("Unexpected PostgreSQL object ownership")

    @staticmethod
    async def _verify_row_security(
        connection: AsyncConnection,
    ) -> None:
        """Проверяет обязательную RLS-защиту таблиц."""
        statement = (
            select(
                PG_CLASS.c.relname,
                PG_CLASS.c.relrowsecurity,
                PG_CLASS.c.relforcerowsecurity,
            )
            .select_from(
                PG_CLASS.join(
                    PG_NAMESPACE,
                    PG_NAMESPACE.c.oid == PG_CLASS.c.relnamespace,
                )
            )
            .where(
                PG_NAMESPACE.c.nspname == "public",
                PG_CLASS.c.relkind.in_(
                    ("r", "p"),
                ),
            )
        )

        result = await connection.execute(statement)

        tables = {
            row.relname: (
                row.relrowsecurity,
                row.relforcerowsecurity,
            )
            for row in result
        }

        for table_name in PROTECTED_TABLES:
            if tables.get(table_name) != (True, True):
                raise PostgresRuntimeRoleError(
                    "Required PostgreSQL RLS protection is missing"
                )
