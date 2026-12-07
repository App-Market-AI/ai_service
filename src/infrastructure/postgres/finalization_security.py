from typing import Final

from sqlalchemy.ext.asyncio import AsyncConnection

from src.infrastructure.postgres.repositories.finalization_security_queries import (
    COLUMN_PRIVILEGES_QUERY,
    FORBIDDEN_TABLE_ACCESS_QUERY,
    RELATION_SECURITY_QUERY,
    RLS_POLICIES_QUERY,
    ROLE_ATTRIBUTES_QUERY,
    SCHEMA_PRIVILEGES_QUERY,
    SECURITY_TRIGGER_QUERY,
    TABLE_PRIVILEGE_QUERY,
)

FINALIZATION_ROLE: Final = "ai_finalization"

SCHEMA_OWNER: Final = "ai_schema_owner"


# Разрешённые колоночные привилегии роли финализации.
FINALIZATION_COLUMN_PRIVILEGES: Final[dict[str, dict[str, frozenset[str]]]] = {
    "ai_execution_commands": {
        "INSERT": frozenset(
            {
                "command_type",
                "caller_id",
                "command_id",
                "request_hash",
                "created_at",
                "expires_at",
            }
        ),
        "UPDATE": frozenset(
            {
                "response",
                "completed_at",
            }
        ),
    },
    "ai_research_runs": {
        "SELECT": frozenset(
            {
                "run_id",
                "tenant_id",
                "user_id",
                "status",
                "attempt",
                "fence",
                "event_seq",
                "cancel_requested",
                "deadline_at",
                "result_kind",
                "error_code",
                "finished_at",
                "expires_at",
                "budget_spent_usd",
                "budget_reserved_usd",
                "budget_unknown_usd",
                "tokens_in",
                "tokens_out",
                "tokens_reserved",
                "tokens_unknown",
                "llm_calls",
                "llm_calls_reserved",
                "llm_calls_unknown",
                "tool_calls",
                "budget_overrun",
                "usage_estimated",
                "usage_version",
            }
        ),
        "UPDATE": frozenset(
            {
                "status",
                "result_kind",
                "error_code",
                "finished_at",
                "expires_at",
                "event_seq",
            }
        ),
    },
    "ai_run_leases": {
        "SELECT": frozenset(
            {
                "run_id",
                "worker_id",
                "fence",
                "heartbeat_at",
                "lease_until",
            }
        ),
        "UPDATE": frozenset(
            {
                "lease_until",
            }
        ),
    },
    "ai_tenant_capacity": {
        "SELECT": frozenset(
            {
                "tenant_id",
                "shard_id",
                "active_runs",
            }
        ),
        "UPDATE": frozenset(
            {
                "active_runs",
            }
        ),
    },
    "ai_capacity_shard": {
        "SELECT": frozenset(
            {
                "shard_id",
                "active_runs",
            }
        ),
        "UPDATE": frozenset(
            {
                "active_runs",
            }
        ),
    },
    "ai_run_results": {
        "INSERT": frozenset(
            {
                "run_id",
                "answer",
                "result_schema_version",
                "usage",
                "warnings",
                "usage_version",
                "created_at",
                "finalized_at",
            }
        ),
    },
    "ai_run_events": {
        "INSERT": frozenset(
            {
                "run_id",
                "seq",
                "type",
                "payload",
                "created_at",
            }
        ),
    },
}


# Табличные привилегии, необходимые для штатной финализации.
FINALIZATION_TABLE_PRIVILEGES: Final[dict[str, frozenset[str]]] = {
    "ai_execution_commands": frozenset(
        {
            "SELECT",
        }
    ),
    "ai_run_leases": frozenset(
        {
            "DELETE",
        }
    ),
}


# Все обязательные RLS Policies роли финализации.
FINALIZATION_RLS_POLICIES: Final[dict[str, frozenset[str]]] = {
    "ai_execution_commands": frozenset(
        {
            "ai_finalization_commands_policy",
        }
    ),
    "ai_research_runs": frozenset(
        {
            "ai_runs_finalization_select_policy",
            "ai_runs_finalization_update_policy",
        }
    ),
    "ai_run_leases": frozenset(
        {
            "ai_finalization_lease_select_policy",
            "ai_finalization_lease_lock_policy",
            "ai_finalization_lease_delete_policy",
        }
    ),
    "ai_tenant_capacity": frozenset(
        {
            "ai_tenant_capacity_finalization_policy",
        }
    ),
    "ai_run_results": frozenset(
        {
            "ai_finalization_result_insert_policy",
        }
    ),
    "ai_run_events": frozenset(
        {
            "ai_finalization_event_insert_policy",
        }
    ),
}


# Обязательные триггеры защиты изменяемых объектов.
FINALIZATION_SECURITY_TRIGGERS: Final[dict[str, str]] = {
    "ai_research_runs": ("ai_guard_finalization_run_transition"),
    "ai_run_leases": ("ai_guard_finalization_lease_mutation"),
    "ai_tenant_capacity": ("ai_guard_finalization_tenant_capacity"),
    "ai_capacity_shard": ("ai_guard_finalization_shard_capacity"),
    "ai_execution_commands": ("ai_guard_finalization_command"),
}

FINALIZATION_ATOMICITY_TRIGGERS: Final[dict[str, tuple[str, ...]]] = {
    "ai_research_runs": ("ai_register_finalization_guard",),
    "ai_tenant_capacity": ("ai_track_finalization_tenant_release",),
    "ai_capacity_shard": ("ai_track_finalization_shard_release",),
    "ai_run_results": ("ai_track_finalization_result",),
    "ai_run_events": ("ai_track_finalization_event",),
    "ai_run_leases": ("ai_track_finalization_lease_delete",),
    "ai_execution_commands": ("ai_track_finalization_receipt",),
    "ai_finalization_guard": ("ai_verify_finalization_atomicity",),
}


FORBIDDEN_FINALIZATION_TABLES: Final = (
    "ai_run_metrics",
    "ai_run_evidence",
    "ai_run_checkpoints",
    "ai_llm_operations",
    "ai_finalization_guard",
)


TABLE_PRIVILEGES: Final = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)


COLUMN_PRIVILEGES: Final = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "REFERENCES",
)


class FinalizationSecurityVerifier:
    """Проверяет обязательную PostgreSQL-защиту финализации."""

    @classmethod
    async def find_violations(
        cls,
        connection: AsyncConnection,
    ) -> list[str]:
        """Возвращает обнаруженные нарушения runtime-безопасности."""
        violations: list[str] = []

        violations.extend(
            await cls._verify_role_attributes(connection),
        )

        violations.extend(
            await cls._verify_schema_privileges(connection),
        )

        violations.extend(
            await cls._verify_relations(connection),
        )

        violations.extend(
            await cls._verify_table_privileges(connection),
        )

        violations.extend(
            await cls._verify_column_privileges(connection),
        )

        violations.extend(
            await cls._verify_rls_policies(connection),
        )

        violations.extend(
            await cls._verify_security_triggers(connection),
        )

        violations.extend(
            await cls._verify_atomicity_triggers(connection),
        )

        violations.extend(
            await cls._verify_forbidden_access(connection),
        )

        return violations

    @staticmethod
    async def _verify_role_attributes(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет атрибуты прямой runtime-роли."""
        result = await connection.execute(
            ROLE_ATTRIBUTES_QUERY,
        )

        row = result.mappings().one_or_none()

        if row is None:
            return ["Finalization role does not exist"]

        if (
            row["rolinherit"]
            or not row["rolcanlogin"]
            or row["rolsuper"]
            or row["rolcreatedb"]
            or row["rolcreaterole"]
            or row["rolreplication"]
            or row["rolbypassrls"]
        ):
            return ["Unsafe finalization role attributes"]

        return []

    @staticmethod
    async def _verify_schema_privileges(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет доступ к рабочей схеме PostgreSQL."""
        result = await connection.execute(
            SCHEMA_PRIVILEGES_QUERY,
        )

        row = result.mappings().one()

        violations: list[str] = []

        if not row["can_use_public"]:
            violations.append(
                "Missing finalization public schema USAGE",
            )

        if row["can_create_public"]:
            violations.append(
                "Unexpected finalization public schema CREATE",
            )

        return violations

    @staticmethod
    async def _verify_relations(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет владельцев таблиц и обязательный FORCE RLS."""
        violations: list[str] = []

        for table_name in FINALIZATION_COLUMN_PRIVILEGES:
            result = await connection.execute(
                RELATION_SECURITY_QUERY,
                {
                    "table_name": table_name,
                },
            )

            row = result.mappings().one_or_none()

            if row is None:
                violations.append(
                    f"Missing finalization table: {table_name}",
                )

                continue

            if row["owner"] != SCHEMA_OWNER:
                violations.append(
                    f"Unexpected table owner: {table_name}",
                )

            if table_name in FINALIZATION_RLS_POLICIES and (
                not row["relrowsecurity"] or not row["relforcerowsecurity"]
            ):
                violations.append(
                    f"Missing FORCE RLS: {table_name}",
                )

        return violations

    @staticmethod
    async def _verify_table_privileges(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет точный набор табличных привилегий."""
        violations: list[str] = []

        for table_name in FINALIZATION_COLUMN_PRIVILEGES:
            allowed = FINALIZATION_TABLE_PRIVILEGES.get(
                table_name,
                frozenset(),
            )

            for privilege in TABLE_PRIVILEGES:
                result = await connection.execute(
                    TABLE_PRIVILEGE_QUERY,
                    {
                        "table_name": f"public.{table_name}",
                        "privilege": privilege,
                    },
                )

                granted = bool(
                    result.scalar_one(),
                )

                if privilege in allowed and not granted:
                    violations.append(
                        f"Missing table privilege: {table_name}.{privilege}",
                    )

                elif privilege not in allowed and granted:
                    violations.append(
                        f"Unexpected table privilege: {table_name}.{privilege}",
                    )

        return violations

    @staticmethod
    async def _verify_column_privileges(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет точный набор колоночных привилегий."""
        violations: list[str] = []

        for table_name, permissions in FINALIZATION_COLUMN_PRIVILEGES.items():
            table_permissions = FINALIZATION_TABLE_PRIVILEGES.get(
                table_name,
                frozenset(),
            )

            for privilege in COLUMN_PRIVILEGES:
                # Табличный GRANT предоставляет привилегию
                # для всех соответствующих колонок таблицы.
                if privilege in table_permissions:
                    continue

                expected = permissions.get(
                    privilege,
                    frozenset(),
                )

                result = await connection.execute(
                    COLUMN_PRIVILEGES_QUERY,
                    {
                        "table_name": table_name,
                        "privilege": privilege,
                    },
                )

                granted = {
                    str(row["column_name"])
                    for row in result.mappings()
                    if row["granted"]
                }

                for column in sorted(expected - granted):
                    violations.append(
                        f"Missing column privilege: {table_name}.{column}.{privilege}",
                    )

                for column in sorted(granted - expected):
                    violations.append(
                        f"Unexpected column privilege: "
                        f"{table_name}.{column}.{privilege}",
                    )

        return violations

    @staticmethod
    async def _verify_rls_policies(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет отсутствие неожиданных применимых RLS Policies."""
        violations: list[str] = []

        for table_name, expected in FINALIZATION_RLS_POLICIES.items():
            result = await connection.execute(
                RLS_POLICIES_QUERY,
                {
                    "table_name": table_name,
                },
            )

            actual = {str(row["policyname"]) for row in result.mappings()}

            for policy in sorted(expected - actual):
                violations.append(
                    f"Missing finalization RLS policy: {table_name}.{policy}",
                )

            for policy in sorted(actual - expected):
                violations.append(
                    f"Unexpected finalization RLS policy: {table_name}.{policy}",
                )

        return violations

    @staticmethod
    async def _verify_security_triggers(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет обязательные триггеры и их функции."""
        violations: list[str] = []

        for table_name, trigger_name in FINALIZATION_SECURITY_TRIGGERS.items():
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
                    f"Missing security trigger: {trigger_name}",
                )

                continue

            if row["enabled"] not in {"O", "A"}:
                violations.append(
                    f"Disabled security trigger: {trigger_name}",
                )

            if (
                row["function_name"] != trigger_name
                or row["function_schema"] != "public"
                or row["function_owner"] != SCHEMA_OWNER
                or row["security_definer"]
            ):
                violations.append(
                    f"Unsafe security trigger function: {trigger_name}",
                )

        return violations

    @staticmethod
    async def _verify_atomicity_triggers(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет обязательные триггеры атомарности."""
        violations: list[str] = []

        for table_name, trigger_names in FINALIZATION_ATOMICITY_TRIGGERS.items():
            for trigger_name in trigger_names:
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
                        f"Missing atomicity trigger: {trigger_name}",
                    )

                    continue

                if row["enabled"] not in {"O", "A"}:
                    violations.append(
                        f"Disabled atomicity trigger: {trigger_name}",
                    )

                if (
                    row["function_name"] != trigger_name
                    or row["function_schema"] != "public"
                    or row["function_owner"] != SCHEMA_OWNER
                    or not row["security_definer"]
                ):
                    violations.append(
                        f"Unsafe atomicity trigger function: {trigger_name}",
                    )

                if trigger_name == "ai_verify_finalization_atomicity":  # noqa: SIM102
                    if not row["deferrable"] or not row["initially_deferred"]:
                        violations.append(
                            "Finalization constraint trigger "
                            "must be initially deferred",
                        )

        return violations

    @staticmethod
    async def _verify_forbidden_access(
        connection: AsyncConnection,
    ) -> list[str]:
        """Проверяет отсутствие доступа к чужим подсистемам."""
        violations: list[str] = []

        for table_name in FORBIDDEN_FINALIZATION_TABLES:
            result = await connection.execute(
                FORBIDDEN_TABLE_ACCESS_QUERY,
                {
                    "table_name": f"public.{table_name}",
                },
            )

            if result.scalar_one():
                violations.append(
                    f"Unexpected finalization table access: {table_name}",
                )

        return violations
