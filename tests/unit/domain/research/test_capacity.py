from dataclasses import replace

import pytest

from src.domain.research.capacity import (
    CapacityInvariantError,
    CapacityLimitError,
    CapacityLimits,
    CapacityOperation,
    CapacityPair,
    CapacityPolicy,
    CapacitySnapshot,
)


@pytest.fixture
def limits():
    """Создаёт стандартные tenant limits."""
    return CapacityLimits(
        max_active=5,
        max_pending_admission=20,
        max_outstanding=25,
    )


@pytest.fixture
def capacity(limits):
    """Создаёт пустое состояние capacity."""
    return CapacitySnapshot(
        limits=limits,
    )


@pytest.mark.parametrize(
    "field_name",
    [
        "max_active",
        "max_pending_admission",
        "max_outstanding",
    ],
)
@pytest.mark.parametrize(
    "value",
    [0, -1, True, 2**31],
)
def test_invalid_limits(limits, field_name, value):
    """Проверяет недопустимые лимиты."""
    with pytest.raises(ValueError):
        replace(
            limits,
            **{field_name: value},
        )


def test_empty_capacity(capacity):
    """Проверяет начальное состояние."""
    assert capacity.pending_runs == 0
    assert capacity.active_runs == 0
    assert capacity.outstanding_runs == 0
    assert capacity.can_admit
    assert not capacity.can_claim


def test_admission(capacity):
    """Проверяет резервирование pending slot."""
    updated = CapacityPolicy.apply(
        capacity,
        CapacityOperation.ADMIT,
    )

    assert updated.pending_runs == 1
    assert updated.active_runs == 0

    assert capacity.pending_runs == 0


def test_claim(capacity):
    """Проверяет перевод pending slot в active."""
    capacity = replace(
        capacity,
        pending_runs=1,
    )

    updated = CapacityPolicy.apply(
        capacity,
        CapacityOperation.CLAIM,
    )

    assert updated.pending_runs == 0
    assert updated.active_runs == 1
    assert updated.outstanding_runs == 1


def test_pending_admission_limit(capacity):
    """Проверяет ограничение pending admission."""
    capacity = replace(
        capacity,
        pending_runs=20,
    )

    with pytest.raises(CapacityLimitError):
        CapacityPolicy.apply(
            capacity,
            CapacityOperation.ADMIT,
        )


def test_outstanding_limit():
    """Проверяет независимый outstanding limit."""
    capacity = CapacitySnapshot(
        limits=CapacityLimits(
            max_active=5,
            max_pending_admission=20,
            max_outstanding=20,
        ),
        active_runs=5,
        pending_runs=15,
    )

    with pytest.raises(CapacityLimitError):
        CapacityPolicy.apply(
            capacity,
            CapacityOperation.ADMIT,
        )


def test_active_limit(capacity):
    """Проверяет ограничение активных Run."""
    capacity = replace(
        capacity,
        pending_runs=1,
        active_runs=5,
    )

    with pytest.raises(CapacityLimitError):
        CapacityPolicy.apply(
            capacity,
            CapacityOperation.CLAIM,
        )


def test_claim_without_pending(capacity):
    """Проверяет запрет claim отсутствующего Run."""
    with pytest.raises(CapacityInvariantError):
        CapacityPolicy.apply(
            capacity,
            CapacityOperation.CLAIM,
        )


def test_release_pending(capacity):
    """Проверяет освобождение pending slot."""
    capacity = replace(
        capacity,
        pending_runs=1,
    )

    updated = CapacityPolicy.apply(
        capacity,
        CapacityOperation.RELEASE_PENDING,
    )

    assert updated.pending_runs == 0


def test_release_active(capacity):
    """Проверяет освобождение active slot."""
    capacity = replace(
        capacity,
        active_runs=1,
    )

    updated = CapacityPolicy.apply(
        capacity,
        CapacityOperation.RELEASE_ACTIVE,
    )

    assert updated.active_runs == 0


@pytest.mark.parametrize(
    "operation",
    [
        CapacityOperation.RELEASE_PENDING,
        CapacityOperation.RELEASE_ACTIVE,
        CapacityOperation.REQUEUE,
    ],
)
def test_cannot_decrease_empty_capacity(
    capacity,
    operation,
):
    """Проверяет запрет отрицательных counters."""
    with pytest.raises(CapacityInvariantError):
        CapacityPolicy.apply(
            capacity,
            operation,
        )


def test_recovery_above_pending_threshold(capacity):
    """Проверяет recovery выше admission threshold."""
    capacity = replace(
        capacity,
        pending_runs=20,
        active_runs=5,
    )

    updated = CapacityPolicy.apply(
        capacity,
        CapacityOperation.REQUEUE,
    )

    assert updated.pending_runs == 21
    assert updated.active_runs == 4
    assert updated.outstanding_runs == 25
    assert not updated.can_admit


def test_requeue_preserves_outstanding(capacity):
    """Проверяет сохранение общей ёмкости при recovery."""
    capacity = replace(
        capacity,
        active_runs=3,
        pending_runs=10,
    )

    updated = CapacityPolicy.apply(
        capacity,
        CapacityOperation.REQUEUE,
    )

    assert updated.outstanding_runs == (capacity.outstanding_runs)


@pytest.mark.parametrize(
    ("pending", "active"),
    [
        (-1, 0),
        (0, -1),
        (20, 6),
        (26, 0),
        (21, 5),
    ],
)
def test_invalid_capacity_snapshot(
    limits,
    pending,
    active,
):
    """Проверяет инварианты snapshot."""
    with pytest.raises(CapacityInvariantError):
        CapacitySnapshot(
            limits=limits,
            pending_runs=pending,
            active_runs=active,
        )


def test_pair_admission(capacity):
    """Проверяет изменение обеих capacity."""
    pair = CapacityPair(
        tenant_id=125,
        global_capacity=capacity,
        tenant_capacity=capacity,
    )

    updated = CapacityPolicy.apply_pair(
        pair,
        CapacityOperation.ADMIT,
    )

    assert updated.global_capacity.pending_runs == 1
    assert updated.tenant_capacity.pending_runs == 1


def test_pair_rejects_tenant_limit(capacity):
    """Проверяет отсутствие изменения global при отказе tenant."""
    global_capacity = CapacitySnapshot(
        limits=CapacityLimits(
            max_active=200,
            max_pending_admission=1000,
            max_outstanding=1200,
        ),
        pending_runs=20,
    )

    tenant_capacity = replace(
        capacity,
        pending_runs=20,
    )

    pair = CapacityPair(
        tenant_id=125,
        global_capacity=global_capacity,
        tenant_capacity=tenant_capacity,
    )

    with pytest.raises(CapacityLimitError):
        CapacityPolicy.apply_pair(
            pair,
            CapacityOperation.ADMIT,
        )

    assert pair.global_capacity.pending_runs == 20
    assert pair.tenant_capacity.pending_runs == 20


def test_pair_rejects_global_limit(capacity):
    """Проверяет запрет admission при глобальном лимите."""
    pair = CapacityPair(
        tenant_id=125,
        global_capacity=replace(
            capacity,
            pending_runs=20,
        ),
        tenant_capacity=capacity,
    )

    with pytest.raises(CapacityLimitError):
        CapacityPolicy.apply_pair(
            pair,
            CapacityOperation.ADMIT,
        )

    assert pair.tenant_capacity.pending_runs == 0


def test_invalid_pair_counters(capacity):
    """Проверяет согласованность глобальных counters."""
    with pytest.raises(CapacityInvariantError):
        CapacityPair(
            tenant_id=125,
            global_capacity=capacity,
            tenant_capacity=replace(
                capacity,
                pending_runs=1,
            ),
        )
