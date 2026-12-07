from datetime import UTC, datetime, timedelta

import pytest

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
)
from src.domain.research.maintenance import (
    MaintenanceAction,
    ResearchMaintenancePolicy,
)

NOW = datetime(
    2026,
    1,
    1,
    tzinfo=UTC,
)

FUTURE = NOW + timedelta(minutes=5)

PAST = NOW - timedelta(seconds=1)


@pytest.mark.parametrize(
    (
        "status",
        "deadline",
        "cancel_requested",
        "attempt",
        "lease_until",
        "expected_action",
    ),
    [
        (
            ResearchStatus.ACCEPTED,
            FUTURE,
            False,
            0,
            None,
            MaintenanceAction.NONE,
        ),
        (
            ResearchStatus.ACCEPTED,
            FUTURE,
            True,
            0,
            None,
            MaintenanceAction.FINALIZE_CANCELLED,
        ),
        (
            ResearchStatus.ACCEPTED,
            PAST,
            False,
            0,
            None,
            MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED,
        ),
        (
            ResearchStatus.ACCEPTED,
            PAST,
            True,
            0,
            None,
            MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED,
        ),
        (
            ResearchStatus.RUNNING,
            FUTURE,
            False,
            1,
            FUTURE,
            MaintenanceAction.NONE,
        ),
        (
            ResearchStatus.RUNNING,
            FUTURE,
            True,
            1,
            FUTURE,
            MaintenanceAction.NONE,
        ),
        (
            ResearchStatus.RUNNING,
            FUTURE,
            True,
            1,
            PAST,
            MaintenanceAction.FINALIZE_CANCELLED,
        ),
        (
            ResearchStatus.RUNNING,
            FUTURE,
            False,
            1,
            PAST,
            MaintenanceAction.NONE,
        ),
        (
            ResearchStatus.RUNNING,
            FUTURE,
            False,
            3,
            PAST,
            MaintenanceAction.FINALIZE_WORKER_LOST,
        ),
        (
            ResearchStatus.RUNNING,
            FUTURE,
            False,
            3,
            FUTURE,
            MaintenanceAction.NONE,
        ),
        (
            ResearchStatus.RUNNING,
            PAST,
            True,
            3,
            PAST,
            MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED,
        ),
        (
            ResearchStatus.RUNNING,
            PAST,
            False,
            1,
            FUTURE,
            MaintenanceAction.FINALIZE_DEADLINE_EXCEEDED,
        ),
    ],
)
def test_maintenance_decision(
    status,
    deadline,
    cancel_requested,
    attempt,
    lease_until,
    expected_action,
):
    """Проверяет матрицу решений Sweeper."""
    decision = ResearchMaintenancePolicy.decide(
        status=status,
        now=NOW,
        deadline_at=deadline,
        cancel_requested=cancel_requested,
        attempt=attempt,
        max_attempts=3,
        lease_until=lease_until,
        accounting_pending=False,
    )

    assert decision.action == expected_action


@pytest.mark.parametrize(
    "status",
    [
        ResearchStatus.SUCCEEDED,
        ResearchStatus.FAILED,
        ResearchStatus.CANCELLED,
    ],
)
def test_terminal_research_is_ignored(
    status,
):
    """Не допускает повторной финализации терминального Run."""
    decision = ResearchMaintenancePolicy.decide(
        status=status,
        now=NOW,
        deadline_at=PAST,
        cancel_requested=True,
        attempt=3,
        max_attempts=3,
        lease_until=None,
        accounting_pending=False,
    )

    assert decision.action == MaintenanceAction.NONE

    assert not decision.should_finalize


def test_maintenance_waits_for_accounting():
    """Не завершает исследование с несогласованными расходами."""
    decision = ResearchMaintenancePolicy.decide(
        status=ResearchStatus.RUNNING,
        now=NOW,
        deadline_at=PAST,
        cancel_requested=False,
        attempt=3,
        max_attempts=3,
        lease_until=PAST,
        accounting_pending=True,
    )

    assert decision.action == MaintenanceAction.WAIT_ACCOUNTING

    assert not decision.should_finalize


def test_maintenance_rejects_missing_running_lease():
    """Обнаруживает нарушение инварианта владения."""
    with pytest.raises(
        ValueError,
        match="Running research does not have a lease",
    ):
        ResearchMaintenancePolicy.decide(
            status=ResearchStatus.RUNNING,
            now=NOW,
            deadline_at=FUTURE,
            cancel_requested=False,
            attempt=1,
            max_attempts=3,
            lease_until=None,
            accounting_pending=False,
        )


def test_deadline_error_code():
    """Возвращает корректную причину завершения по Deadline."""
    decision = ResearchMaintenancePolicy.decide(
        status=ResearchStatus.ACCEPTED,
        now=NOW,
        deadline_at=PAST,
        cancel_requested=False,
        attempt=0,
        max_attempts=3,
        lease_until=None,
        accounting_pending=False,
    )

    assert decision.status == ResearchStatus.FAILED

    assert decision.error_code == ResearchErrorCode.DEADLINE_EXCEEDED

    assert decision.should_finalize


def test_worker_lost_error_code():
    """Возвращает корректную причину исчерпания попыток."""
    decision = ResearchMaintenancePolicy.decide(
        status=ResearchStatus.RUNNING,
        now=NOW,
        deadline_at=FUTURE,
        cancel_requested=False,
        attempt=3,
        max_attempts=3,
        lease_until=PAST,
        accounting_pending=False,
    )

    assert decision.status == ResearchStatus.FAILED

    assert decision.error_code == ResearchErrorCode.WORKER_LOST

    assert decision.should_finalize
