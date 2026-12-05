from dataclasses import replace

import pytest

from src.domain.research.capacity import (
    CapacityInvariantError,
    CapacityLimitError,
    CapacityLimits,
    CapacityOperation,
    CapacitySnapshot,
)
from src.domain.research.validation import MAX_INT64
from src.domain.tenant.shard_capacity import (
    CapacityAllocation,
    CapacityTopology,
    CapacityTransfer,
    CapacityTransferPolicy,
    ShardCapacityPair,
    ShardCapacityPolicy,
    ShardCapacitySnapshot,
    ShardCount,
    ShardID,
    TenantCapacitySnapshot,
    TenantShardMapping,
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

TENANT_LIMITS = CapacityLimits(
    max_active=5,
    max_pending_admission=20,
    max_outstanding=25,
)


def make_shard(
    shard_id: int = 5,
    *,
    pending: int = 0,
    active: int = 0,
    limits: CapacityLimits = SHARD_LIMITS,
) -> ShardCapacitySnapshot:
    """Создаёт состояние capacity shard."""
    return ShardCapacitySnapshot(
        shard_id=ShardID(shard_id),
        capacity=CapacitySnapshot(
            limits=limits,
            pending_runs=pending,
            active_runs=active,
        ),
    )


def make_tenant(
    tenant_id: int = 125,
    *,
    shard_id: int = 5,
    pending: int = 0,
    active: int = 0,
) -> TenantCapacitySnapshot:
    """Создаёт состояние capacity tenant."""
    return TenantCapacitySnapshot(
        tenant_id=tenant_id,
        shard_id=ShardID(shard_id),
        capacity=CapacitySnapshot(
            limits=TENANT_LIMITS,
            pending_runs=pending,
            active_runs=active,
        ),
    )


def make_topology() -> CapacityTopology:
    """Создаёт начальную topology из восьми шардов."""
    shard_count = ShardCount(8)

    return CapacityTopology(
        global_limits=GLOBAL_LIMITS,
        shard_count=shard_count,
        shards=CapacityAllocation.allocate(
            global_limits=GLOBAL_LIMITS,
            shard_count=shard_count,
        ),
    )


def make_pair(
    *,
    shard_pending: int = 10,
    shard_active: int = 2,
    tenant_pending: int = 5,
    tenant_active: int = 1,
) -> ShardCapacityPair:
    """Создаёт согласованную пару shard и tenant."""
    return ShardCapacityPair(
        shard=make_shard(
            pending=shard_pending,
            active=shard_active,
        ),
        tenant=make_tenant(
            pending=tenant_pending,
            active=tenant_active,
        ),
    )


@pytest.mark.parametrize(
    "value",
    [0, 1, 7, 32767],
)
def test_valid_shard_id(value):
    """Разрешает поддерживаемые shard identifiers."""
    assert ShardID(value).value == value


@pytest.mark.parametrize(
    "value",
    [-1, 32768, True, False, 1.5, "1"],
)
def test_invalid_shard_id(value):
    """Запрещает некорректные shard identifiers."""
    with pytest.raises(ValueError):
        ShardID(value)


@pytest.mark.parametrize(
    "value",
    [1, 8, 16, 32768],
)
def test_valid_shard_count(value):
    """Разрешает допустимое количество шардов."""
    assert ShardCount(value).value == value


@pytest.mark.parametrize(
    "value",
    [0, -1, 32769, True, False, 1.5],
)
def test_invalid_shard_count(value):
    """Запрещает недопустимую topology."""
    with pytest.raises(ValueError):
        ShardCount(value)


def test_shard_count_contains():
    """Проверяет принадлежность shard текущей topology."""
    count = ShardCount(8)

    assert count.contains(ShardID(0))
    assert count.contains(ShardID(7))

    assert not count.contains(ShardID(8))


@pytest.mark.parametrize(
    ("tenant_id", "expected"),
    [
        (1, 1),
        (7, 7),
        (8, 0),
        (125, 5),
        (126, 6),
        (127, 7),
        (128, 0),
        (133, 5),
        (MAX_INT64, 7),
    ],
)
def test_tenant_shard_mapping(
    tenant_id,
    expected,
):
    """Проверяет стабильное распределение tenants."""
    mapping = TenantShardMapping(
        ShardCount(8),
    )

    assert mapping.resolve(tenant_id) == ShardID(
        expected,
    )


@pytest.mark.parametrize(
    "tenant_id",
    [0, -1, True, False, "125", MAX_INT64 + 1],
)
def test_invalid_tenant_id(tenant_id):
    """Запрещает некорректные tenant identifiers."""
    with pytest.raises(ValueError):
        TenantShardMapping().resolve(
            tenant_id,
        )


def test_valid_persisted_tenant_mapping():
    """Разрешает корректное сохранённое распределение."""
    TenantShardMapping().validate(
        tenant_id=125,
        shard_id=ShardID(5),
    )


def test_invalid_persisted_tenant_mapping():
    """Отклоняет tenant в неправильном shard."""
    with pytest.raises(
        CapacityInvariantError,
        match="Tenant shard mapping mismatch",
    ):
        TenantShardMapping().validate(
            tenant_id=125,
            shard_id=ShardID(6),
        )


def test_mapping_is_deterministic():
    """Гарантирует одинаковый результат повторного вычисления."""
    first = TenantShardMapping(
        ShardCount(8),
    )

    second = TenantShardMapping(
        ShardCount(8),
    )

    for tenant_id in range(1, 1001):
        assert first.resolve(
            tenant_id,
        ) == second.resolve(
            tenant_id,
        )


def test_shard_count_change_changes_mapping():
    """Показывает необходимость контролируемого resharding."""
    old_mapping = TenantShardMapping(
        ShardCount(8),
    )

    new_mapping = TenantShardMapping(
        ShardCount(16),
    )

    assert old_mapping.resolve(125) == ShardID(5)

    assert new_mapping.resolve(125) == ShardID(13)


def test_equal_capacity_allocation():
    """Равномерно распределяет глобальные лимиты."""
    shards = CapacityAllocation.allocate(
        global_limits=GLOBAL_LIMITS,
        shard_count=ShardCount(8),
    )

    assert len(shards) == 8

    for index, shard in enumerate(shards):
        assert shard.shard_id == ShardID(index)

        assert shard.limits == SHARD_LIMITS

        assert shard.pending_runs == 0

        assert shard.active_runs == 0


def test_capacity_allocation_with_remainder():
    """Распределяет остатки без потери глобальных ресурсов."""
    limits = CapacityLimits(
        max_active=203,
        max_pending_admission=1003,
        max_outstanding=1206,
    )

    shards = CapacityAllocation.allocate(
        global_limits=limits,
        shard_count=ShardCount(8),
    )

    assert [shard.limits.max_active for shard in shards] == [
        26,
        26,
        26,
        25,
        25,
        25,
        25,
        25,
    ]

    assert sum(shard.limits.max_pending_admission for shard in shards) == 1003

    assert sum(shard.limits.max_outstanding for shard in shards) == 1206

    CapacityTopology(
        global_limits=limits,
        shard_count=ShardCount(8),
        shards=shards,
    )


def test_single_shard_allocation():
    """Сохраняет полную ёмкость при одном шарде."""
    shards = CapacityAllocation.allocate(
        global_limits=GLOBAL_LIMITS,
        shard_count=ShardCount(1),
    )

    assert len(shards) == 1

    assert shards[0].shard_id == ShardID(0)

    assert shards[0].limits == GLOBAL_LIMITS


@pytest.mark.parametrize(
    "shard_count",
    [1, 2, 3, 4, 7, 8, 16, 32, 64],
)
def test_allocation_preserves_global_limits(
    shard_count,
):
    """Проверяет сохранение capacity при разной topology."""
    topology = CapacityTopology(
        global_limits=GLOBAL_LIMITS,
        shard_count=ShardCount(shard_count),
        shards=CapacityAllocation.allocate(
            global_limits=GLOBAL_LIMITS,
            shard_count=ShardCount(shard_count),
        ),
    )

    assert topology.global_snapshot().limits == GLOBAL_LIMITS

    assert topology.total_active_runs == 0

    assert topology.total_pending_runs == 0


@pytest.mark.parametrize(
    ("operation", "pending_delta", "active_delta"),
    [
        (CapacityOperation.ADMIT, 1, 0),
        (CapacityOperation.CLAIM, -1, 1),
        (CapacityOperation.RELEASE_PENDING, -1, 0),
        (CapacityOperation.RELEASE_ACTIVE, 0, -1),
        (CapacityOperation.REQUEUE, 1, -1),
    ],
)
def test_shard_capacity_operations(
    operation,
    pending_delta,
    active_delta,
):
    """Проверяет согласованное изменение обоих counters."""
    original = make_pair()

    updated = ShardCapacityPolicy.apply(
        original,
        operation,
    )

    assert updated.shard.pending_runs == (original.shard.pending_runs + pending_delta)

    assert updated.shard.active_runs == (original.shard.active_runs + active_delta)

    assert updated.tenant.capacity.pending_runs == (
        original.tenant.capacity.pending_runs + pending_delta
    )

    assert updated.tenant.capacity.active_runs == (
        original.tenant.capacity.active_runs + active_delta
    )

    assert original.shard.pending_runs == 10

    assert original.shard.active_runs == 2


def test_shard_admission_exhausted():
    """Запрещает admission при заполненном шарде."""
    pair = make_pair(
        shard_pending=125,
        shard_active=0,
        tenant_pending=5,
        tenant_active=0,
    )

    assert not pair.can_admit

    with pytest.raises(CapacityLimitError):
        ShardCapacityPolicy.apply(
            pair,
            CapacityOperation.ADMIT,
        )


def test_tenant_admission_exhausted():
    """Запрещает превышение индивидуального лимита."""
    pair = make_pair(
        shard_pending=30,
        shard_active=2,
        tenant_pending=20,
        tenant_active=1,
    )

    assert pair.shard.can_admit

    assert not pair.can_admit

    with pytest.raises(CapacityLimitError):
        ShardCapacityPolicy.apply(
            pair,
            CapacityOperation.ADMIT,
        )

    assert pair.shard.pending_runs == 30


def test_shard_active_limit():
    """Запрещает Claim без доступного активного слота."""
    pair = make_pair(
        shard_pending=10,
        shard_active=25,
        tenant_pending=5,
        tenant_active=1,
    )

    assert not pair.can_claim

    with pytest.raises(CapacityLimitError):
        ShardCapacityPolicy.apply(
            pair,
            CapacityOperation.CLAIM,
        )


def test_tenant_active_limit():
    """Запрещает Claim при исчерпании tenant capacity."""
    pair = make_pair(
        shard_pending=10,
        shard_active=10,
        tenant_pending=5,
        tenant_active=5,
    )

    assert pair.shard.can_claim

    assert not pair.can_claim

    with pytest.raises(CapacityLimitError):
        ShardCapacityPolicy.apply(
            pair,
            CapacityOperation.CLAIM,
        )


def test_requeue_can_exceed_pending_threshold():
    """Разрешает Recovery уже принятого исследования."""
    pair = make_pair(
        shard_pending=125,
        shard_active=25,
        tenant_pending=20,
        tenant_active=5,
    )

    updated = ShardCapacityPolicy.apply(
        pair,
        CapacityOperation.REQUEUE,
    )

    assert updated.shard.pending_runs == 126

    assert updated.shard.active_runs == 24

    assert updated.shard.outstanding_runs == 150

    assert updated.tenant.capacity.pending_runs == 21

    assert updated.tenant.capacity.active_runs == 4

    assert not updated.can_admit

    assert updated.can_claim


def test_pair_rejects_wrong_shard():
    """Запрещает изменение counters чужого шарда."""
    with pytest.raises(CapacityInvariantError):
        ShardCapacityPair(
            shard=make_shard(
                shard_id=6,
            ),
            tenant=make_tenant(
                tenant_id=125,
                shard_id=5,
            ),
        )


@pytest.mark.parametrize(
    ("shard_pending", "shard_active"),
    [
        (4, 2),
        (10, 0),
    ],
)
def test_pair_rejects_inconsistent_counters(
    shard_pending,
    shard_active,
):
    """Запрещает tenant counters больше shard counters."""
    with pytest.raises(CapacityInvariantError):
        make_pair(
            shard_pending=shard_pending,
            shard_active=shard_active,
            tenant_pending=5,
            tenant_active=1,
        )


def test_topology_rejects_missing_shard():
    """Требует наличие всех ожидаемых шардов."""
    topology = make_topology()

    with pytest.raises(CapacityInvariantError):
        replace(
            topology,
            shards=topology.shards[:-1],
        )


def test_topology_rejects_duplicate_shard():
    """Запрещает повтор одного shard identifier."""
    topology = make_topology()

    shards = (
        *topology.shards[:-1],
        topology.shards[0],
    )

    with pytest.raises(CapacityInvariantError):
        replace(
            topology,
            shards=shards,
        )


def test_topology_rejects_unknown_shard():
    """Запрещает shard за пределами topology."""
    topology = make_topology()

    shards = (
        *topology.shards[:-1],
        make_shard(shard_id=8),
    )

    with pytest.raises(CapacityInvariantError):
        replace(
            topology,
            shards=shards,
        )


@pytest.mark.parametrize(
    "field_name",
    [
        "max_active",
        "max_pending_admission",
        "max_outstanding",
    ],
)
def test_topology_rejects_excessive_limits(
    field_name,
):
    """Запрещает увеличение выделенного global capacity."""
    topology = make_topology()

    shard = topology.shards[0]

    limits = replace(
        shard.limits,
        **{
            field_name: (
                getattr(
                    shard.limits,
                    field_name,
                )
                + 1
            ),
        },
    )

    updated_shard = replace(
        shard,
        capacity=replace(
            shard.capacity,
            limits=limits,
        ),
    )

    with pytest.raises(CapacityInvariantError):
        replace(
            topology,
            shards=(
                updated_shard,
                *topology.shards[1:],
            ),
        )


def test_topology_validates_tenant_counters():
    """Проверяет сумму counters tenants внутри шарда."""
    topology = make_topology()

    shard = make_shard(
        shard_id=5,
        pending=7,
        active=3,
    )

    topology = replace(
        topology,
        shards=tuple(
            shard if item.shard_id == shard.shard_id else item
            for item in topology.shards
        ),
    )

    tenants = [
        make_tenant(
            tenant_id=125,
            pending=5,
            active=1,
        ),
        make_tenant(
            tenant_id=133,
            pending=2,
            active=2,
        ),
    ]

    topology.validate_tenant_counters(
        tenants,
    )

    snapshot = topology.global_snapshot()

    assert snapshot.pending_runs == 7

    assert snapshot.active_runs == 3

    assert snapshot.outstanding_runs == 10


def test_topology_detects_counter_drift():
    """Обнаруживает несогласованность aggregate counters."""
    topology = make_topology()

    with pytest.raises(
        CapacityInvariantError,
        match="pending counters differ",
    ):
        topology.validate_tenant_counters(
            [
                make_tenant(
                    pending=1,
                ),
            ],
        )


def test_topology_rejects_duplicate_tenant():
    """Запрещает двойной учёт одного tenant."""
    topology = make_topology()

    tenant = make_tenant()

    with pytest.raises(
        CapacityInvariantError,
        match="Duplicate tenant",
    ):
        topology.validate_tenant_counters(
            [tenant, tenant],
        )


def test_capacity_transfer():
    """Переносит свободные лимиты между шардами."""
    source = make_shard(
        shard_id=1,
        pending=10,
        active=5,
    )

    target = make_shard(
        shard_id=5,
        pending=100,
        active=25,
    )

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        active_slots=10,
        pending_slots=20,
        outstanding_slots=30,
    )

    result = CapacityTransferPolicy.apply(
        source=source,
        target=target,
        transfer=transfer,
    )

    assert result.source.limits == CapacityLimits(
        max_active=15,
        max_pending_admission=105,
        max_outstanding=120,
    )

    assert result.target.limits == CapacityLimits(
        max_active=35,
        max_pending_admission=145,
        max_outstanding=180,
    )

    assert result.source.active_runs == 5

    assert result.source.pending_runs == 10

    assert result.target.active_runs == 25

    assert result.target.pending_runs == 100

    assert source.limits == SHARD_LIMITS

    assert target.limits == SHARD_LIMITS


def test_transfer_cannot_remove_active_slots_in_use():
    """Запрещает уменьшение лимита ниже active counters."""
    source = make_shard(
        shard_id=1,
        active=20,
    )

    target = make_shard(
        shard_id=5,
    )

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        active_slots=6,
    )

    with pytest.raises(
        CapacityLimitError,
        match="free active capacity",
    ):
        CapacityTransferPolicy.apply(
            source=source,
            target=target,
            transfer=transfer,
        )


def test_transfer_cannot_remove_outstanding_in_use():
    """Запрещает уменьшение hard outstanding limit."""
    source = make_shard(
        shard_id=1,
        pending=125,
        active=20,
    )

    target = make_shard(
        shard_id=5,
    )

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        outstanding_slots=6,
    )

    with pytest.raises(
        CapacityLimitError,
        match="free outstanding capacity",
    ):
        CapacityTransferPolicy.apply(
            source=source,
            target=target,
            transfer=transfer,
        )


def test_transfer_cannot_increase_pending_overflow():
    """Не увеличивает превышение pending admission threshold."""
    source = make_shard(
        shard_id=1,
        pending=126,
        active=24,
    )

    target = make_shard(
        shard_id=5,
    )

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        pending_slots=1,
    )

    with pytest.raises(
        CapacityLimitError,
        match="free pending capacity",
    ):
        CapacityTransferPolicy.apply(
            source=source,
            target=target,
            transfer=transfer,
        )


def test_transfer_cannot_create_zero_limit():
    """Сохраняет положительный capacity limit."""
    source = make_shard(
        shard_id=1,
    )

    target = make_shard(
        shard_id=5,
    )

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        active_slots=25,
    )

    with pytest.raises(CapacityLimitError):
        CapacityTransferPolicy.apply(
            source=source,
            target=target,
            transfer=transfer,
        )


def test_transfer_preserves_limit_relationships():
    """Не позволяет active limit превышать outstanding."""
    source = make_shard(
        shard_id=1,
    )

    target = make_shard(
        shard_id=5,
        limits=CapacityLimits(
            max_active=5,
            max_pending_admission=5,
            max_outstanding=5,
        ),
    )

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        active_slots=1,
    )

    with pytest.raises(CapacityLimitError):
        CapacityTransferPolicy.apply(
            source=source,
            target=target,
            transfer=transfer,
        )


@pytest.mark.parametrize(
    ("source_id", "target_id"),
    [
        (1, 5),
        (5, 1),
    ],
)
def test_transfer_lock_order(
    source_id,
    target_id,
):
    """Определяет одинаковый порядок блокировок."""
    transfer = CapacityTransfer(
        source_shard_id=ShardID(source_id),
        target_shard_id=ShardID(target_id),
        active_slots=1,
    )

    assert transfer.lock_order == (
        ShardID(1),
        ShardID(5),
    )


def test_transfer_preserves_global_capacity():
    """Проверяет глобальные инварианты после переноса."""
    topology = make_topology()

    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        active_slots=10,
        pending_slots=20,
        outstanding_slots=30,
    )

    result = CapacityTransferPolicy.apply(
        source=topology.get_shard(
            transfer.source_shard_id,
        ),
        target=topology.get_shard(
            transfer.target_shard_id,
        ),
        transfer=transfer,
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

    assert updated.global_limits == GLOBAL_LIMITS

    assert sum(shard.limits.max_active for shard in updated.shards) == 200

    assert sum(shard.limits.max_pending_admission for shard in updated.shards) == 1000

    assert sum(shard.limits.max_outstanding for shard in updated.shards) == 1200

    assert updated.total_outstanding_runs == topology.total_outstanding_runs


def test_transfer_rejects_same_shard():
    """Запрещает перенос ресурсов в тот же shard."""
    with pytest.raises(ValueError):
        CapacityTransfer(
            source_shard_id=ShardID(1),
            target_shard_id=ShardID(1),
            active_slots=1,
        )


def test_transfer_rejects_empty_transfer():
    """Запрещает перенос без изменения ресурсов."""
    with pytest.raises(ValueError):
        CapacityTransfer(
            source_shard_id=ShardID(1),
            target_shard_id=ShardID(5),
        )


@pytest.mark.parametrize(
    "value",
    [-1, True, False, 1.5, "10", 2**31],
)
def test_transfer_rejects_invalid_slots(value):
    """Запрещает некорректное количество ресурсов."""
    with pytest.raises(ValueError):
        CapacityTransfer(
            source_shard_id=ShardID(1),
            target_shard_id=ShardID(5),
            active_slots=value,
        )


def test_transfer_rejects_source_mismatch():
    """Запрещает использование неправильного source shard."""
    transfer = CapacityTransfer(
        source_shard_id=ShardID(1),
        target_shard_id=ShardID(5),
        active_slots=1,
    )

    with pytest.raises(CapacityInvariantError):
        CapacityTransferPolicy.apply(
            source=make_shard(
                shard_id=2,
            ),
            target=make_shard(
                shard_id=5,
            ),
            transfer=transfer,
        )
