from unittest.mock import MagicMock

import pytest

from src.infrastructure.postgres.adapters.transactional_maintenance import (
    TransactionalMaintenanceAdapter,
)

ACCOUNTING_FIELDS = (
    "budget_reserved_usd",
    "budget_unknown_usd",
    "tokens_reserved",
    "tokens_unknown",
    "llm_calls_reserved",
    "llm_calls_unknown",
)


def test_maintenance_accepts_settled_accounting():
    """Разрешает обработку согласованного учёта ресурсов."""
    run = dict.fromkeys(
        ACCOUNTING_FIELDS,
        0,
    )

    assert not TransactionalMaintenanceAdapter._accounting_pending(
        run,
    )


@pytest.mark.parametrize(
    "field",
    ACCOUNTING_FIELDS,
)
def test_maintenance_detects_unsettled_accounting(
    field,
):
    """Обнаруживает каждый вид незавершённого учёта."""
    run = dict.fromkeys(
        ACCOUNTING_FIELDS,
        0,
    )

    run[field] = 1

    assert TransactionalMaintenanceAdapter._accounting_pending(
        run,
    )


@pytest.mark.parametrize(
    "max_attempts",
    [
        0,
        1,
        2,
        4,
        100,
        True,
        3.0,
        "3",
    ],
)
def test_maintenance_rejects_inconsistent_attempt_policy(
    max_attempts,
):
    """Запрещает политику попыток, отличную от PostgreSQL."""
    with pytest.raises(
        ValueError,
        match="must match PostgreSQL policy",
    ):
        TransactionalMaintenanceAdapter(
            session_factory=MagicMock(),
            max_attempts=max_attempts,
            retention_days=30,
        )


def test_maintenance_accepts_protected_attempt_policy():
    """Принимает согласованное ограничение количества попыток."""
    TransactionalMaintenanceAdapter(
        session_factory=MagicMock(),
        max_attempts=3,
        retention_days=30,
    )
