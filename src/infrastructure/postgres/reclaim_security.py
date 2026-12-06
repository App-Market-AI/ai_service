from dataclasses import dataclass

from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncConnection

from src.infrastructure.postgres.catalog import (
    PG_CLASS,
    PG_NAMESPACE,
    PG_PROC,
    PG_ROLES,
    PG_TRIGGER,
)


@dataclass(frozen=True, slots=True)
class ReclaimTriggerRequirement:
    """Описывает обязательный защитный trigger."""

    table_name: str

    trigger_name: str

    function_name: str

    deferrable: bool = False

    initially_deferred: bool = False


REQUIRED_RECLAIM_TRIGGERS = (
    ReclaimTriggerRequirement(
        table_name="ai_research_runs",
        trigger_name="ai_guard_claim_run_transition",
        function_name="ai_guard_claim_run_transition",
    ),
    ReclaimTriggerRequirement(
        table_name="ai_run_leases",
        trigger_name="ai_guard_claim_lease_transition",
        function_name="ai_guard_claim_lease_transition",
    ),
    ReclaimTriggerRequirement(
        table_name="ai_research_runs",
        trigger_name="ai_validate_reclaimed_ownership",
        function_name="ai_validate_reclaimed_ownership",
        deferrable=True,
        initially_deferred=True,
    ),
)


class ReclaimSecurityVerifier:
    """Проверяет обязательную PostgreSQL-защиту Reclaim."""

    @staticmethod
    async def find_violations(
        connection: AsyncConnection,
    ) -> tuple[str, ...]:
        """Возвращает нарушения конфигурации Reclaim Security."""
        relation_namespace = PG_NAMESPACE.alias(
            "relation_namespace",
        )

        function_namespace = PG_NAMESPACE.alias(
            "function_namespace",
        )

        function_owner = PG_ROLES.alias(
            "function_owner",
        )

        statement = (
            select(
                PG_CLASS.c.relname.label("table_name"),
                PG_TRIGGER.c.tgname.label("trigger_name"),
                cast(
                    PG_TRIGGER.c.tgenabled,
                    String(),
                ).label("enabled"),
                PG_TRIGGER.c.tgdeferrable.label("deferrable"),
                PG_TRIGGER.c.tginitdeferred.label(
                    "initially_deferred",
                ),
                PG_PROC.c.proname.label("function_name"),
                PG_PROC.c.prosecdef.label("security_definer"),
                function_namespace.c.nspname.label(
                    "function_schema",
                ),
                function_owner.c.rolname.label(
                    "function_owner",
                ),
            )
            .select_from(
                PG_TRIGGER.join(
                    PG_CLASS,
                    PG_CLASS.c.oid == PG_TRIGGER.c.tgrelid,
                )
                .join(
                    relation_namespace,
                    relation_namespace.c.oid == PG_CLASS.c.relnamespace,
                )
                .join(
                    PG_PROC,
                    PG_PROC.c.oid == PG_TRIGGER.c.tgfoid,
                )
                .join(
                    function_namespace,
                    function_namespace.c.oid == PG_PROC.c.pronamespace,
                )
                .join(
                    function_owner,
                    function_owner.c.oid == PG_PROC.c.proowner,
                )
            )
            .where(
                relation_namespace.c.nspname == "public",
                PG_TRIGGER.c.tgisinternal.is_(False),
                PG_TRIGGER.c.tgname.in_(
                    tuple(
                        requirement.trigger_name
                        for requirement in REQUIRED_RECLAIM_TRIGGERS
                    ),
                ),
            )
        )

        result = await connection.execute(statement)

        triggers = {
            (
                row["table_name"],
                row["trigger_name"],
            ): row
            for row in result.mappings()
        }

        violations: list[str] = []

        for requirement in REQUIRED_RECLAIM_TRIGGERS:
            key = (
                requirement.table_name,
                requirement.trigger_name,
            )

            trigger = triggers.get(key)

            if trigger is None:
                violations.append(
                    f"Missing trigger: {requirement.trigger_name}",
                )
                continue

            if trigger["enabled"] not in ("O", "A"):
                violations.append(
                    f"Disabled trigger: {requirement.trigger_name}",
                )

            if (
                trigger["function_name"] != requirement.function_name
                or trigger["function_schema"] != "public"
                or trigger["function_owner"] != "ai_schema_owner"
                or trigger["security_definer"]
            ):
                violations.append(
                    f"Invalid trigger function: {requirement.trigger_name}",
                )

            if (
                trigger["deferrable"] != requirement.deferrable
                or trigger["initially_deferred"] != requirement.initially_deferred
            ):
                violations.append(
                    f"Invalid trigger deferral: {requirement.trigger_name}",
                )

        return tuple(violations)
