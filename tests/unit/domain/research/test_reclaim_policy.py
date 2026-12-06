from datetime import UTC, datetime, timedelta

import pytest

from src.domain.research.reclaim import (
    ReclaimPolicy,
    ReclaimStatus,
)

NOW = datetime(
    2026,
    12,
    7,
    tzinfo=UTC,
)


@pytest.fixture
def reclaim_arguments():
    """Создаёт параметры исследования с истёкшей Lease."""
    return {
        "now": NOW,
        "deadline_at": NOW + timedelta(seconds=120),
        "lease_until": NOW - timedelta(seconds=1),
        "is_running": True,
        "cancel_requested": False,
        "attempt": 1,
        "has_unknown_llm_operations": False,
        "checkpoint_is_safe": True,
    }


def test_reclaim_accepts_expired_running(
    reclaim_arguments,
):
    """Разрешает безопасный перехват исследования."""
    decision = ReclaimPolicy().evaluate(
        **reclaim_arguments,
    )

    assert decision.eligible

    assert decision.status == ReclaimStatus.ELIGIBLE


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {"is_running": False},
            ReclaimStatus.NOT_RUNNING,
        ),
        (
            {
                "lease_until": NOW + timedelta(seconds=30),
            },
            ReclaimStatus.LEASE_ACTIVE,
        ),
        (
            {"deadline_at": NOW},
            ReclaimStatus.DEADLINE_EXCEEDED,
        ),
        (
            {"cancel_requested": True},
            ReclaimStatus.CANCEL_REQUESTED,
        ),
        (
            {"attempt": 3},
            ReclaimStatus.ATTEMPTS_EXHAUSTED,
        ),
        (
            {"attempt": 4},
            ReclaimStatus.ATTEMPTS_EXHAUSTED,
        ),
        (
            {"has_unknown_llm_operations": True},
            ReclaimStatus.UNKNOWN_LLM_OPERATIONS,
        ),
        (
            {"checkpoint_is_safe": False},
            ReclaimStatus.UNSAFE_CHECKPOINT,
        ),
    ],
)
def test_reclaim_rejects_unsafe_recovery(
    reclaim_arguments,
    overrides,
    expected,
):
    """Запрещает небезопасное восстановление исследования."""
    reclaim_arguments.update(overrides)

    decision = ReclaimPolicy().evaluate(
        **reclaim_arguments,
    )

    assert not decision.eligible

    assert decision.status == expected


def test_reclaim_accepts_exact_lease_expiration(
    reclaim_arguments,
):
    """Разрешает перехват в момент истечения Lease."""
    reclaim_arguments["lease_until"] = NOW

    decision = ReclaimPolicy().evaluate(
        **reclaim_arguments,
    )

    assert decision.eligible


def test_reclaim_accepts_last_attempt(
    reclaim_arguments,
):
    """Разрешает последнее допустимое поколение выполнения."""
    reclaim_arguments["attempt"] = 2

    decision = ReclaimPolicy(
        max_attempts=3,
    ).evaluate(
        **reclaim_arguments,
    )

    assert decision.eligible


def test_reclaim_calculates_new_lease():
    """Создаёт новый срок владения исследованием."""
    lease_until = ReclaimPolicy(
        lease_seconds=60,
    ).calculate_lease_until(
        now=NOW,
        deadline_at=NOW + timedelta(seconds=120),
    )

    assert lease_until == NOW + timedelta(seconds=60)


def test_reclaim_limits_lease_by_deadline():
    """Не продлевает новое владение за пределы deadline."""
    deadline = NOW + timedelta(seconds=20)

    lease_until = ReclaimPolicy().calculate_lease_until(
        now=NOW,
        deadline_at=deadline,
    )

    assert lease_until == deadline


def test_reclaim_rejects_expired_deadline():
    """Не создаёт Lease после завершения deadline."""
    with pytest.raises(
        ValueError,
        match="Research deadline has expired",
    ):
        ReclaimPolicy().calculate_lease_until(
            now=NOW,
            deadline_at=NOW,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_attempts": 0},
        {"max_attempts": -1},
        {"max_attempts": True},
        {"max_attempts": 1.5},
        {"max_attempts": 4},
        {"max_attempts": 100},
        {"lease_seconds": 0},
        {"lease_seconds": -1},
        {"lease_seconds": True},
        {"lease_seconds": 1.5},
    ],
)
def test_invalid_reclaim_policy(overrides):
    """Отклоняет некорректную конфигурацию восстановления."""
    with pytest.raises(ValueError):
        ReclaimPolicy(**overrides)
