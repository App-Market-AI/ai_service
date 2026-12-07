from unittest.mock import AsyncMock, Mock

import pytest

from src.infrastructure.postgres.finalization_security import (
    FINALIZATION_COLUMN_PRIVILEGES,
    FINALIZATION_RLS_POLICIES,
    FINALIZATION_SECURITY_TRIGGERS,
    FINALIZATION_TABLE_PRIVILEGES,
    FinalizationSecurityVerifier,
)


def test_finalization_can_read_budget_overrun():
    """Проверяет ранее отсутствовавшую SELECT-привилегию."""
    permissions = FINALIZATION_COLUMN_PRIVILEGES["ai_research_runs"]

    assert "budget_overrun" in permissions["SELECT"]

    assert "budget_overrun" not in permissions["UPDATE"]


@pytest.mark.parametrize(
    "column",
    [
        "tenant_id",
        "user_id",
        "attempt",
        "fence",
        "budget_spent_usd",
        "budget_reserved_usd",
        "budget_unknown_usd",
        "usage_version",
        "usage_estimated",
        "tokens_in",
        "tokens_out",
    ],
)
def test_finalization_protects_research_columns(column):
    """Не разрешает изменение identity и учёта ресурсов."""
    permissions = FINALIZATION_COLUMN_PRIVILEGES["ai_research_runs"]

    assert column not in permissions["UPDATE"]


def test_finalization_cannot_modify_terminal_artifacts():
    """Разрешает только создание терминальных артефактов."""
    for table in (
        "ai_run_results",
        "ai_run_events",
    ):
        assert set(
            FINALIZATION_COLUMN_PRIVILEGES[table],
        ) == {"INSERT"}

        assert table not in FINALIZATION_TABLE_PRIVILEGES


def test_finalization_can_delete_only_lease():
    """Ограничивает табличную DELETE-привилегию."""
    tables = {
        name
        for name, privileges in (FINALIZATION_TABLE_PRIVILEGES.items())
        if "DELETE" in privileges
    }

    assert tables == {
        "ai_run_leases",
    }


def test_finalization_requires_lease_security_guard():
    """Требует защитный триггер Worker Lease."""
    assert (
        FINALIZATION_SECURITY_TRIGGERS["ai_run_leases"]
        == "ai_guard_finalization_lease_mutation"
    )


def test_finalization_requires_receipt_security_guard():
    """Требует защиту неизменяемости Command Receipt."""
    assert (
        FINALIZATION_SECURITY_TRIGGERS["ai_execution_commands"]
        == "ai_guard_finalization_command"
    )


def test_finalization_requires_registry_policies():
    """Требует отдельные SELECT и UPDATE RLS Policies."""
    assert FINALIZATION_RLS_POLICIES["ai_research_runs"] == {
        "ai_runs_finalization_select_policy",
        "ai_runs_finalization_update_policy",
    }


@pytest.mark.asyncio
async def test_security_verifier_collects_violations(
    monkeypatch,
):
    """Не игнорирует нарушения отдельных проверок."""
    checks = (
        "_verify_role_attributes",
        "_verify_schema_privileges",
        "_verify_relations",
        "_verify_table_privileges",
        "_verify_column_privileges",
        "_verify_rls_policies",
        "_verify_security_triggers",
        "_verify_atomicity_triggers",
        "_verify_forbidden_access",
    )

    for check in checks:
        monkeypatch.setattr(
            FinalizationSecurityVerifier,
            check,
            AsyncMock(
                return_value=[check],
            ),
        )

    connection = Mock()

    violations = await FinalizationSecurityVerifier.find_violations(
        connection,
    )

    assert violations == list(checks)


def test_finalization_requires_atomicity_guard():
    """Запрещает прямой доступ к журналу атомарности."""
    from src.infrastructure.postgres.finalization_security import (
        FORBIDDEN_FINALIZATION_TABLES,
    )

    assert "ai_finalization_guard" in FORBIDDEN_FINALIZATION_TABLES


def test_finalization_requires_deferred_constraint_trigger():
    """Требует проверку полноты транзакции."""
    from src.infrastructure.postgres.finalization_security import (
        FINALIZATION_ATOMICITY_TRIGGERS,
    )

    assert FINALIZATION_ATOMICITY_TRIGGERS["ai_finalization_guard"] == (
        "ai_verify_finalization_atomicity",
    )
