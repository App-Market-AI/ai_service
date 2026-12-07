from datetime import UTC, datetime, timedelta

import pytest

from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import (
    FinalizationOperation,
    FinalizationPolicy,
    FinalizationStatus,
)


@pytest.fixture
def policy_arguments():
    """Создаёт параметры действительного поколения исследования."""
    now = datetime.now(UTC)

    return {
        "operation": FinalizationOperation.COMPLETE,
        "now": now,
        "current_status": ResearchStatus.RUNNING,
        "deadline_at": now + timedelta(seconds=300),
        "cancel_requested": False,
        "expected_worker_id": "worker-test",
        "expected_fence": 5,
        "run_fence": 5,
        "actual_worker_id": "worker-test",
        "lease_fence": 5,
        "lease_until": now + timedelta(seconds=60),
    }


@pytest.mark.parametrize(
    ("operation", "expected_status"),
    [
        (
            FinalizationOperation.COMPLETE,
            ResearchStatus.SUCCEEDED,
        ),
        (
            FinalizationOperation.FAIL,
            ResearchStatus.FAILED,
        ),
    ],
)
def test_policy_allows_valid_finalization(
    policy_arguments,
    operation,
    expected_status,
):
    """Разрешает финализацию действительного поколения."""
    policy_arguments["operation"] = operation

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.APPLIED

    assert decision.target_status == expected_status


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("current_status", ResearchStatus.ACCEPTED),
        ("current_status", ResearchStatus.SUCCEEDED),
        ("current_status", ResearchStatus.FAILED),
        ("current_status", ResearchStatus.CANCELLED),
        ("run_fence", 6),
        ("lease_fence", 6),
        ("lease_fence", None),
        ("actual_worker_id", "foreign-worker"),
        ("actual_worker_id", None),
        ("lease_until", None),
    ],
)
def test_policy_rejects_invalid_ownership(
    policy_arguments,
    field,
    value,
):
    """Отклоняет команды без подтверждённого владения."""
    policy_arguments[field] = value

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.LEASE_LOST

    assert decision.target_status is None


def test_policy_rejects_expired_lease(
    policy_arguments,
):
    """Запрещает финализацию после истечения Lease."""
    policy_arguments["lease_until"] = policy_arguments["now"]

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.LEASE_LOST


def test_policy_rejects_expired_deadline(
    policy_arguments,
):
    """Запрещает завершение после истечения Deadline."""
    policy_arguments["deadline_at"] = policy_arguments["now"]

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.DEADLINE_EXCEEDED


def test_policy_rejects_cancel_requested(
    policy_arguments,
):
    """Запрещает финализацию при запрошенной отмене."""
    policy_arguments["cancel_requested"] = True

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.CANCEL_REQUESTED


def test_policy_prioritizes_deadline_over_cancellation(
    policy_arguments,
):
    """Сохраняет приоритет истёкшего Deadline."""
    policy_arguments["cancel_requested"] = True

    policy_arguments["deadline_at"] = policy_arguments["now"]

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.DEADLINE_EXCEEDED


def test_policy_prioritizes_ownership_validation(
    policy_arguments,
):
    """Не раскрывает состояние исследования чужому Worker."""
    policy_arguments["actual_worker_id"] = "foreign-worker"

    policy_arguments["deadline_at"] = policy_arguments["now"]

    policy_arguments["cancel_requested"] = True

    decision = FinalizationPolicy.evaluate(
        **policy_arguments,
    )

    assert decision.status == FinalizationStatus.LEASE_LOST
