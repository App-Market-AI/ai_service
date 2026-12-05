from dataclasses import replace
from fractions import Fraction

import pytest

from src.domain.research.capacity import (
    CapacityLimits,
    CapacitySnapshot,
)
from src.domain.tenant.capacity_rebalancer import (
    CapacityRebalancerConfig,
    CapacityRebalancerPolicy,
    ShardPressure,
)
from src.domain.tenant.shard_capacity import (
    CapacityAllocation,
    CapacityTopology,
    CapacityTransferPolicy,
    ShardCapacitySnapshot,
    ShardCount,
    ShardID,
)

GLOBAL_LIMITS = CapacityLimits(
    max_active=200,
    max_pending_admission=1000,
    max_outstanding=1200,
)

SHARD_LIMITS = CapacityLimits(
    max_active=25,
    max_pending_admission=125,
    max_outstanding=150,
)


def make_shard(
    shard_id: int,
    *,
    pending: int = 0,
    active: int = 0,
    limits: CapacityLimits = SHARD_LIMITS,
) -> ShardCapacitySnapshot:
    """Создаёт snapshot шарда."""
    return ShardCapacitySnapshot(
        shard_id=ShardID(shard_id),
        capacity=CapacitySnapshot(
            limits=limits,
            pending_runs=pending,
            active_runs=active,
        ),
    )


def make_topology(
    *overrides: ShardCapacitySnapshot,
) -> CapacityTopology:
    """Создаёт topology с указанными состояниями шардов."""
    shards = CapacityAllocation.allocate(
        global_limits=GLOBAL_LIMITS,
        shard_count=ShardCount(8),
    )

    replacements = {shard.shard_id: shard for shard in overrides}

    return CapacityTopology(
        global_limits=GLOBAL_LIMITS,
        shard_count=ShardCount(8),
        shards=tuple(replacements.get(shard.shard_id, shard) for shard in shards),
    )


@pytest.fixture
def policy():
    """Создаёт стандартную политику перераспределения."""
    return CapacityRebalancerPolicy()


def test_shard_pressure():
    """Проверяет расчёт загрузки."""
    shard = make_shard(
        5,
        pending=100,
        active=25,
    )

    pressure = ShardPressure.from_shard(shard)

    assert pressure.active == Fraction(1)

    assert pressure.pending == Fraction(4, 5)

    assert pressure.outstanding == Fraction(5, 6)

    assert pressure.maximum == Fraction(1)


def test_pending_pressure_can_exceed_one():
    """Учитывает допустимый pending overflow."""
    shard = make_shard(
        5,
        pending=126,
        active=24,
    )

    pressure = ShardPressure.from_shard(shard)

    assert pressure.pending > 1


def test_no_rebalancing_for_empty_topology(policy):
    """Не изменяет лимиты пустых шардов."""
    assert policy.plan(make_topology()) is None


def test_active_capacity_transfer(policy):
    """Переносит active capacity перегруженному шарду."""
    source = make_shard(
        1,
        active=5,
    )

    target = make_shard(
        5,
        active=25,
    )

    plan = policy.plan_transfer(
        source=source,
        target=target,
    )

    assert plan is not None

    assert plan.transfer.active_slots == 3

    assert plan.transfer.pending_slots == 0

    assert plan.transfer.outstanding_slots == 0


def test_pending_capacity_transfer(policy):
    """Переносит pending capacity перегруженному шарду."""
    plan = policy.plan_transfer(
        source=make_shard(1),
        target=make_shard(
            5,
            pending=125,
        ),
    )

    assert plan is not None

    assert plan.transfer.pending_slots == 14


def test_overloaded_donor_is_rejected(policy):
    """Не забирает ресурсы у загруженного донора."""
    result = policy.plan_transfer(
        source=make_shard(
            1,
            active=20,
        ),
        target=make_shard(
            5,
            active=25,
        ),
    )

    assert result is None


def test_same_shard_is_rejected(policy):
    """Запрещает перераспределение внутри одного шарда."""
    shard = make_shard(
        5,
        active=25,
    )

    assert (
        policy.plan_transfer(
            source=shard,
            target=shard,
        )
        is None
    )


def test_most_loaded_target_selected(policy):
    """Выбирает наиболее загруженный shard."""
    topology = make_topology(
        make_shard(
            5,
            active=23,
        ),
        make_shard(
            6,
            active=25,
        ),
    )

    plan = policy.plan(topology)

    assert plan is not None

    assert plan.transfer.target_shard_id == ShardID(6)


def test_donor_selection_is_deterministic(policy):
    """Выбирает донора детерминированно."""
    topology = make_topology(
        make_shard(
            5,
            active=25,
        ),
    )

    plan = policy.plan(topology)

    assert plan is not None

    assert plan.transfer.source_shard_id == ShardID(0)


def test_no_donor_available(policy):
    """Не изменяет topology при общей высокой нагрузке."""
    topology = make_topology(
        *(
            make_shard(
                shard_id,
                active=25,
            )
            for shard_id in range(8)
        )
    )

    assert policy.plan(topology) is None


def test_donor_reserve_is_preserved(policy):
    """Сохраняет безопасную загрузку донора."""
    source = make_shard(
        1,
        active=12,
    )

    target = make_shard(
        5,
        active=25,
    )

    plan = policy.plan_transfer(
        source=source,
        target=target,
    )

    assert plan is not None

    assert plan.transfer.active_slots == 1

    result = CapacityTransferPolicy.apply(
        source=source,
        target=target,
        transfer=plan.transfer,
    )

    assert result.source.limits.max_active == 24

    assert ShardPressure.from_shard(result.source).active <= Fraction(1, 2)


def test_global_limits_are_preserved(policy):
    """Проверяет неизменность глобальных лимитов."""
    topology = make_topology(
        make_shard(
            5,
            pending=125,
            active=25,
        ),
    )

    plan = policy.plan(topology)

    assert plan is not None

    result = CapacityTransferPolicy.apply(
        source=topology.get_shard(
            plan.transfer.source_shard_id,
        ),
        target=topology.get_shard(
            plan.transfer.target_shard_id,
        ),
        transfer=plan.transfer,
    )

    replacements = {
        result.source.shard_id: result.source,
        result.target.shard_id: result.target,
    }

    updated = replace(
        topology,
        shards=tuple(
            replacements.get(
                shard.shard_id,
                shard,
            )
            for shard in topology.shards
        ),
    )

    assert updated.global_limits == topology.global_limits

    assert updated.total_pending_runs == (topology.total_pending_runs)

    assert updated.total_active_runs == (topology.total_active_runs)


@pytest.mark.parametrize(
    "overrides",
    [
        {"target_pressure_percent": 0},
        {"target_pressure_percent": 101},
        {"donor_pressure_percent": -1},
        {"donor_pressure_percent": 90},
        {"max_active_transfer": 0},
        {"max_pending_transfer": 0},
        {"max_outstanding_transfer": 0},
        {"min_active_capacity": 0},
        {"min_pending_capacity": 0},
        {"min_outstanding_capacity": 0},
    ],
)
def test_invalid_rebalancer_config(overrides):
    """Отклоняет недопустимую конфигурацию."""
    with pytest.raises(ValueError):
        CapacityRebalancerConfig(**overrides)
