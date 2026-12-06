from datetime import UTC, datetime, timedelta

import pytest

from src.domain.research.heartbeat import (
    HeartbeatPolicy,
    LeaseHeartbeatStatus,
)

NOW = datetime(
    2026,
    12,
    1,
    tzinfo=UTC,
)


@pytest.fixture
def heartbeat_arguments():
    """Создаёт параметры действующего владения."""
    return {
        "now": NOW,
        "deadline_at": NOW + timedelta(seconds=120),
        "lease_until": NOW + timedelta(seconds=30),
        "is_running": True,
        "cancel_requested": False,
        "expected_worker_id": "worker-01",
        "actual_worker_id": "worker-01",
        "expected_fence": 1,
        "actual_fence": 1,
    }


def test_heartbeat_extends_lease(
    heartbeat_arguments,
):
    """Продлевает действующую Worker Lease."""
    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.status == (LeaseHeartbeatStatus.EXTENDED)

    assert decision.lease_until == (NOW + timedelta(seconds=60))


def test_heartbeat_respects_deadline(
    heartbeat_arguments,
):
    """Не продлевает Lease за пределы deadline."""
    deadline = NOW + timedelta(seconds=45)

    heartbeat_arguments["deadline_at"] = deadline

    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.status == (LeaseHeartbeatStatus.EXTENDED)

    assert decision.lease_until == deadline


def test_heartbeat_does_not_shorten_lease(
    heartbeat_arguments,
):
    """Не уменьшает срок действующей Lease."""
    lease_until = NOW + timedelta(seconds=90)

    heartbeat_arguments["lease_until"] = lease_until

    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.lease_until == lease_until


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "is_running": False,
        },
        {
            "actual_worker_id": "another-worker",
        },
        {
            "actual_fence": 2,
        },
        {
            "lease_until": NOW,
        },
        {
            "lease_until": NOW - timedelta(seconds=1),
        },
    ],
)
def test_heartbeat_rejects_invalid_ownership(
    heartbeat_arguments,
    overrides,
):
    """Отклоняет недействительное владение."""
    heartbeat_arguments.update(overrides)

    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.status == (LeaseHeartbeatStatus.LEASE_LOST)

    assert decision.lease_until is None


def test_heartbeat_detects_cancellation(
    heartbeat_arguments,
):
    """Возвращает признак запрошенной отмены."""
    heartbeat_arguments["cancel_requested"] = True

    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.status == (LeaseHeartbeatStatus.CANCEL_REQUESTED)

    assert decision.lease_until is None


def test_heartbeat_detects_expired_deadline(
    heartbeat_arguments,
):
    """Обнаруживает истёкший deadline."""
    heartbeat_arguments["deadline_at"] = NOW

    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.status == (LeaseHeartbeatStatus.DEADLINE_EXCEEDED)

    assert decision.lease_until is None


def test_deadline_has_priority_over_cancellation(
    heartbeat_arguments,
):
    """Проверяет приоритет deadline над отменой."""
    heartbeat_arguments["deadline_at"] = NOW

    heartbeat_arguments["cancel_requested"] = True

    decision = HeartbeatPolicy().evaluate(
        **heartbeat_arguments,
    )

    assert decision.status == (LeaseHeartbeatStatus.DEADLINE_EXCEEDED)


@pytest.mark.parametrize(
    "lease_seconds",
    [
        0,
        -1,
        True,
        1.5,
        None,
    ],
)
def test_invalid_heartbeat_policy(
    lease_seconds,
):
    """Отклоняет некорректную продолжительность Lease."""
    with pytest.raises(ValueError):
        HeartbeatPolicy(
            lease_seconds=lease_seconds,
        )
