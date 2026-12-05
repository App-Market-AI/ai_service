from collections.abc import Iterable
from dataclasses import dataclass, replace

from src.domain.research.capacity import (
    MAX_INT32,
    CapacityInvariantError,
    CapacityLimitError,
    CapacityLimits,
    CapacityOperation,
    CapacityPolicy,
    CapacitySnapshot,
)
from src.domain.research.validation import (
    MAX_INT64,
    validate_integer,
)

DEFAULT_SHARD_COUNT = 8

MAX_SHARD_COUNT = 32_768


@dataclass(frozen=True, slots=True)
class ShardID:
    """Уникальный идентификатор capacity shard."""

    value: int

    def __post_init__(self) -> None:
        """Проверяет допустимый диапазон идентификатора."""
        validate_integer(
            self.value,
            field_name="shard_id",
            minimum=0,
            maximum=MAX_SHARD_COUNT - 1,
        )


@dataclass(frozen=True, slots=True)
class ShardCount:
    """Количество шардов в текущей топологии."""

    value: int = DEFAULT_SHARD_COUNT

    def __post_init__(self) -> None:
        """Проверяет допустимое количество шардов."""
        validate_integer(
            self.value,
            field_name="shard_count",
            minimum=1,
            maximum=MAX_SHARD_COUNT,
        )

    def contains(
        self,
        shard_id: ShardID,
    ) -> bool:
        """Проверяет принадлежность шарда текущей топологии."""
        return 0 <= shard_id.value < self.value


@dataclass(frozen=True, slots=True)
class TenantShardMapping:
    """Определяет принадлежность tenant к capacity shard."""

    shard_count: ShardCount = ShardCount()

    def __post_init__(self) -> None:
        """Проверяет конфигурацию распределения."""
        if not isinstance(
            self.shard_count,
            ShardCount,
        ):
            raise ValueError("Invalid shard count")  # noqa: TRY004

    def resolve(
        self,
        tenant_id: int,
    ) -> ShardID:
        """Вычисляет стабильный shard для tenant."""
        validate_integer(
            tenant_id,
            field_name="tenant_id",
            minimum=1,
            maximum=MAX_INT64,
        )

        return ShardID(
            value=tenant_id % self.shard_count.value,
        )

    def validate(
        self,
        *,
        tenant_id: int,
        shard_id: ShardID,
    ) -> None:
        """Проверяет корректность сохранённого tenant mapping."""
        expected = self.resolve(tenant_id)

        if shard_id != expected:
            raise CapacityInvariantError("Tenant shard mapping mismatch")


@dataclass(frozen=True, slots=True)
class ShardCapacitySnapshot:
    """Неизменяемое состояние capacity отдельного шарда."""

    shard_id: ShardID

    capacity: CapacitySnapshot

    def __post_init__(self) -> None:
        """Проверяет корректность состояния шарда."""
        if not isinstance(self.shard_id, ShardID):
            raise ValueError("Invalid shard ID")  # noqa: TRY004

        if not isinstance(
            self.capacity,
            CapacitySnapshot,
        ):
            raise ValueError("Invalid shard capacity")  # noqa: TRY004

    @property
    def limits(self) -> CapacityLimits:
        """Возвращает выделенные шарду ограничения."""
        return self.capacity.limits

    @property
    def pending_runs(self) -> int:
        """Возвращает количество ожидающих Run."""
        return self.capacity.pending_runs

    @property
    def active_runs(self) -> int:
        """Возвращает количество выполняемых Run."""
        return self.capacity.active_runs

    @property
    def outstanding_runs(self) -> int:
        """Возвращает количество незавершённых Run."""
        return self.capacity.outstanding_runs

    @property
    def can_admit(self) -> bool:
        """Проверяет возможность нового admission."""
        return self.capacity.can_admit

    @property
    def can_claim(self) -> bool:
        """Проверяет возможность назначения Run."""
        return self.capacity.can_claim


@dataclass(frozen=True, slots=True)
class TenantCapacitySnapshot:
    """Состояние ёмкости tenant с привязкой к шарду."""

    tenant_id: int

    shard_id: ShardID

    capacity: CapacitySnapshot

    def __post_init__(self) -> None:
        """Проверяет идентификаторы и capacity."""
        validate_integer(
            self.tenant_id,
            field_name="tenant_id",
            minimum=1,
            maximum=MAX_INT64,
        )

        if not isinstance(
            self.shard_id,
            ShardID,
        ):
            raise ValueError("Invalid shard ID")  # noqa: TRY004

        if not isinstance(
            self.capacity,
            CapacitySnapshot,
        ):
            raise ValueError("Invalid tenant capacity")  # noqa: TRY004


@dataclass(frozen=True, slots=True)
class ShardCapacityPair:
    """Объединяет состояние шарда и принадлежащего ему tenant."""

    shard: ShardCapacitySnapshot

    tenant: TenantCapacitySnapshot

    def __post_init__(self) -> None:
        """Проверяет согласованность capacity counters."""
        if not isinstance(
            self.shard,
            ShardCapacitySnapshot,
        ):
            raise ValueError("Invalid shard snapshot")  # noqa: TRY004

        if not isinstance(
            self.tenant,
            TenantCapacitySnapshot,
        ):
            raise ValueError("Invalid tenant snapshot")  # noqa: TRY004

        if self.shard.shard_id != self.tenant.shard_id:
            raise CapacityInvariantError("Tenant belongs to another shard")

        if self.tenant.capacity.pending_runs > self.shard.pending_runs:
            raise CapacityInvariantError("Tenant pending exceeds shard pending")

        if self.tenant.capacity.active_runs > self.shard.active_runs:
            raise CapacityInvariantError("Tenant active exceeds shard active")

    @property
    def can_admit(self) -> bool:
        """Проверяет наличие ресурсов для нового исследования."""
        return self.shard.can_admit and self.tenant.capacity.can_admit

    @property
    def can_claim(self) -> bool:
        """Проверяет наличие ресурсов для назначения Run."""
        return self.shard.can_claim and self.tenant.capacity.can_claim


class ShardCapacityPolicy:
    """Управляет согласованным изменением shard и tenant capacity."""

    @staticmethod
    def apply(
        pair: ShardCapacityPair,
        operation: CapacityOperation,
    ) -> ShardCapacityPair:
        """Возвращает новое состояние после capacity operation."""
        updated_shard = CapacityPolicy.apply(
            pair.shard.capacity,
            operation,
        )

        updated_tenant = CapacityPolicy.apply(
            pair.tenant.capacity,
            operation,
        )

        return ShardCapacityPair(
            shard=replace(
                pair.shard,
                capacity=updated_shard,
            ),
            tenant=replace(
                pair.tenant,
                capacity=updated_tenant,
            ),
        )


class CapacityAllocation:
    """Распределяет глобальные лимиты между capacity shards."""

    @staticmethod
    def _split(
        total: int,
        shard_count: int,
    ) -> tuple[int, ...]:
        """Равномерно распределяет целочисленный лимит."""
        quotient, remainder = divmod(
            total,
            shard_count,
        )

        return tuple(
            quotient + int(shard_id < remainder) for shard_id in range(shard_count)
        )

    @classmethod
    def allocate(
        cls,
        *,
        global_limits: CapacityLimits,
        shard_count: ShardCount,
    ) -> tuple[ShardCapacitySnapshot, ...]:
        """Создаёт первоначальное распределение пустых шардов."""
        if not isinstance(
            global_limits,
            CapacityLimits,
        ):
            raise ValueError("Invalid global limits")  # noqa: TRY004

        if not isinstance(
            shard_count,
            ShardCount,
        ):
            raise ValueError("Invalid shard count")  # noqa: TRY004

        count = shard_count.value

        if (
            min(
                global_limits.max_active,
                global_limits.max_pending_admission,
                global_limits.max_outstanding,
            )
            < count
        ):
            raise CapacityLimitError(
                "Global limits are insufficient for shard allocation"
            )

        active_limits = cls._split(
            global_limits.max_active,
            count,
        )

        pending_limits = cls._split(
            global_limits.max_pending_admission,
            count,
        )

        outstanding_limits = cls._split(
            global_limits.max_outstanding,
            count,
        )

        return tuple(
            ShardCapacitySnapshot(
                shard_id=ShardID(shard_id),
                capacity=CapacitySnapshot(
                    limits=CapacityLimits(
                        max_active=active_limits[shard_id],
                        max_pending_admission=(pending_limits[shard_id]),
                        max_outstanding=(outstanding_limits[shard_id]),
                    ),
                ),
            )
            for shard_id in range(count)
        )


@dataclass(frozen=True, slots=True)
class CapacityTopology:
    """Описывает распределение глобальной ёмкости."""

    global_limits: CapacityLimits

    shard_count: ShardCount

    shards: tuple[ShardCapacitySnapshot, ...]

    def __post_init__(self) -> None:
        """Проверяет структуру и глобальные лимиты topology."""
        if not isinstance(
            self.global_limits,
            CapacityLimits,
        ):
            raise ValueError("Invalid global limits")  # noqa: TRY004

        if not isinstance(
            self.shard_count,
            ShardCount,
        ):
            raise ValueError("Invalid shard count")  # noqa: TRY004

        if not isinstance(self.shards, tuple):
            raise ValueError("Shards must be immutable")  # noqa: TRY004

        if len(self.shards) != self.shard_count.value:
            raise CapacityInvariantError("Invalid number of capacity shards")

        actual_ids: set[int] = set()

        for shard in self.shards:
            if not isinstance(
                shard,
                ShardCapacitySnapshot,
            ):
                raise ValueError("Invalid shard snapshot")  # noqa: TRY004

            shard_id = shard.shard_id.value

            if shard_id in actual_ids:
                raise CapacityInvariantError("Duplicate capacity shard")

            actual_ids.add(shard_id)

        expected_ids = set(
            range(self.shard_count.value),
        )

        if actual_ids != expected_ids:
            raise CapacityInvariantError("Invalid capacity shard IDs")

        self._validate_allocated_limits()

    def _validate_allocated_limits(self) -> None:
        """Проверяет сохранение глобальной ёмкости."""
        total_active = sum(shard.limits.max_active for shard in self.shards)

        total_pending = sum(shard.limits.max_pending_admission for shard in self.shards)

        total_outstanding = sum(shard.limits.max_outstanding for shard in self.shards)

        if total_active != self.global_limits.max_active:
            raise CapacityInvariantError(
                "Allocated active limits differ from global limit"
            )

        if total_pending != self.global_limits.max_pending_admission:
            raise CapacityInvariantError(
                "Allocated pending limits differ from global limit"
            )

        if total_outstanding != self.global_limits.max_outstanding:
            raise CapacityInvariantError(
                "Allocated outstanding limits differ from global limit"
            )

    @property
    def total_pending_runs(self) -> int:
        """Возвращает общее количество ожидающих Run."""
        return sum(shard.pending_runs for shard in self.shards)

    @property
    def total_active_runs(self) -> int:
        """Возвращает общее количество выполняемых Run."""
        return sum(shard.active_runs for shard in self.shards)

    @property
    def total_outstanding_runs(self) -> int:
        """Возвращает общее количество незавершённых Run."""
        return self.total_pending_runs + self.total_active_runs

    def global_snapshot(self) -> CapacitySnapshot:
        """Формирует агрегированное состояние глобальной ёмкости."""
        return CapacitySnapshot(
            limits=self.global_limits,
            pending_runs=self.total_pending_runs,
            active_runs=self.total_active_runs,
        )

    def get_shard(
        self,
        shard_id: ShardID,
    ) -> ShardCapacitySnapshot:
        """Возвращает состояние указанного шарда."""
        if not self.shard_count.contains(shard_id):
            raise ValueError("Unknown capacity shard")

        for shard in self.shards:
            if shard.shard_id == shard_id:
                return shard

        raise CapacityInvariantError("Capacity shard not found")

    def validate_tenant_counters(
        self,
        tenants: Iterable[TenantCapacitySnapshot],
    ) -> None:
        """Проверяет соответствие tenant и shard counters."""
        mapping = TenantShardMapping(
            self.shard_count,
        )

        pending_by_shard = {shard.shard_id: 0 for shard in self.shards}

        active_by_shard = {shard.shard_id: 0 for shard in self.shards}

        seen_tenants: set[int] = set()

        for tenant in tenants:
            if tenant.tenant_id in seen_tenants:
                raise CapacityInvariantError("Duplicate tenant capacity snapshot")

            seen_tenants.add(
                tenant.tenant_id,
            )

            mapping.validate(
                tenant_id=tenant.tenant_id,
                shard_id=tenant.shard_id,
            )

            pending_by_shard[tenant.shard_id] += tenant.capacity.pending_runs

            active_by_shard[tenant.shard_id] += tenant.capacity.active_runs

        for shard in self.shards:
            if pending_by_shard[shard.shard_id] != shard.pending_runs:
                raise CapacityInvariantError("Tenant and shard pending counters differ")

            if active_by_shard[shard.shard_id] != shard.active_runs:
                raise CapacityInvariantError("Tenant and shard active counters differ")


@dataclass(frozen=True, slots=True)
class CapacityTransfer:
    """Запрос перераспределения лимитов между шардами."""

    source_shard_id: ShardID

    target_shard_id: ShardID

    active_slots: int = 0

    pending_slots: int = 0

    outstanding_slots: int = 0

    def __post_init__(self) -> None:
        """Проверяет параметры переноса capacity."""
        if not isinstance(
            self.source_shard_id,
            ShardID,
        ):
            raise ValueError("Invalid source shard")  # noqa: TRY004

        if not isinstance(
            self.target_shard_id,
            ShardID,
        ):
            raise ValueError("Invalid target shard")  # noqa: TRY004

        if self.source_shard_id == self.target_shard_id:
            raise ValueError("Source and target shards must differ")

        for field_name, value in (
            ("active_slots", self.active_slots),
            ("pending_slots", self.pending_slots),
            (
                "outstanding_slots",
                self.outstanding_slots,
            ),
        ):
            validate_integer(
                value,
                field_name=field_name,
                minimum=0,
                maximum=MAX_INT32,
            )

        if (
            self.active_slots == 0
            and self.pending_slots == 0
            and self.outstanding_slots == 0
        ):
            raise ValueError("Capacity transfer must not be empty")

    @property
    def lock_order(self) -> tuple[ShardID, ShardID]:
        """Возвращает детерминированный порядок блокировок."""
        if self.source_shard_id.value < self.target_shard_id.value:
            return (
                self.source_shard_id,
                self.target_shard_id,
            )

        return (
            self.target_shard_id,
            self.source_shard_id,
        )


@dataclass(frozen=True, slots=True)
class CapacityTransferResult:
    """Результат перераспределения лимитов."""

    source: ShardCapacitySnapshot

    target: ShardCapacitySnapshot


class CapacityTransferPolicy:
    """Безопасно перераспределяет лимиты между шардами."""

    @staticmethod
    def _build_limits(
        *,
        current: CapacityLimits,
        active_delta: int,
        pending_delta: int,
        outstanding_delta: int,
    ) -> CapacityLimits:
        """Формирует новые лимиты после перераспределения."""
        try:
            return CapacityLimits(
                max_active=(current.max_active + active_delta),
                max_pending_admission=(current.max_pending_admission + pending_delta),
                max_outstanding=(current.max_outstanding + outstanding_delta),
            )

        except ValueError as exc:
            raise CapacityLimitError(
                "Transfer produces invalid capacity limits"
            ) from exc

    @classmethod
    def apply(
        cls,
        *,
        source: ShardCapacitySnapshot,
        target: ShardCapacitySnapshot,
        transfer: CapacityTransfer,
    ) -> CapacityTransferResult:
        """Перераспределяет лимиты без изменения counters."""
        if source.shard_id != transfer.source_shard_id:
            raise CapacityInvariantError("Source shard mismatch")

        if target.shard_id != transfer.target_shard_id:
            raise CapacityInvariantError("Target shard mismatch")

        source_limits = cls._build_limits(
            current=source.limits,
            active_delta=-transfer.active_slots,
            pending_delta=-transfer.pending_slots,
            outstanding_delta=(-transfer.outstanding_slots),
        )

        target_limits = cls._build_limits(
            current=target.limits,
            active_delta=transfer.active_slots,
            pending_delta=transfer.pending_slots,
            outstanding_delta=(transfer.outstanding_slots),
        )

        # Не вытесняем уже выполняемые исследования.
        if source_limits.max_active < source.active_runs:
            raise CapacityLimitError("Transfer exceeds free active capacity")

        # Не вытесняем уже принятые исследования.
        if source_limits.max_outstanding < source.outstanding_runs:
            raise CapacityLimitError("Transfer exceeds free outstanding capacity")

        # Не увеличиваем существующее превышение
        # pending admission threshold.
        minimum_pending_limit = min(
            source.pending_runs,
            source.limits.max_pending_admission,
        )

        if source_limits.max_pending_admission < minimum_pending_limit:
            raise CapacityLimitError("Transfer exceeds free pending capacity")

        updated_source = replace(
            source,
            capacity=replace(
                source.capacity,
                limits=source_limits,
            ),
        )

        updated_target = replace(
            target,
            capacity=replace(
                target.capacity,
                limits=target_limits,
            ),
        )

        return CapacityTransferResult(
            source=updated_source,
            target=updated_target,
        )
