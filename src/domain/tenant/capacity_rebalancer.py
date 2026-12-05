from dataclasses import dataclass
from fractions import Fraction

from src.domain.research.capacity import (
    MAX_INT32,
    CapacityLimitError,
)
from src.domain.research.validation import validate_integer
from src.domain.tenant.shard_capacity import (
    CapacityTopology,
    CapacityTransfer,
    CapacityTransferPolicy,
    ShardCapacitySnapshot,
)


@dataclass(frozen=True, slots=True)
class CapacityRebalancerConfig:
    """Конфигурация политики перераспределения ёмкости."""

    target_pressure_percent: int = 90

    donor_pressure_percent: int = 50

    max_active_transfer: int = 5

    max_pending_transfer: int = 20

    max_outstanding_transfer: int = 25

    min_active_capacity: int = 5

    min_pending_capacity: int = 20

    min_outstanding_capacity: int = 25

    def __post_init__(self) -> None:
        """Проверяет параметры политики перераспределения."""
        validate_integer(
            self.target_pressure_percent,
            field_name="target_pressure_percent",
            minimum=1,
            maximum=100,
        )

        validate_integer(
            self.donor_pressure_percent,
            field_name="donor_pressure_percent",
            minimum=0,
            maximum=99,
        )

        if self.donor_pressure_percent >= self.target_pressure_percent:
            raise ValueError("Donor pressure must be lower than target pressure")

        for field_name, value in (
            ("max_active_transfer", self.max_active_transfer),
            ("max_pending_transfer", self.max_pending_transfer),
            (
                "max_outstanding_transfer",
                self.max_outstanding_transfer,
            ),
            ("min_active_capacity", self.min_active_capacity),
            ("min_pending_capacity", self.min_pending_capacity),
            (
                "min_outstanding_capacity",
                self.min_outstanding_capacity,
            ),
        ):
            validate_integer(
                value,
                field_name=field_name,
                minimum=1,
                maximum=MAX_INT32,
            )


@dataclass(frozen=True, slots=True)
class ShardPressure:
    """Оценивает загруженность отдельных ресурсов шарда."""

    active: Fraction

    pending: Fraction

    outstanding: Fraction

    @property
    def maximum(self) -> Fraction:
        """Возвращает максимальную загрузку ресурса."""
        return max(
            self.active,
            self.pending,
            self.outstanding,
        )

    @classmethod
    def from_shard(
        cls,
        shard: ShardCapacitySnapshot,
    ) -> ShardPressure:
        """Вычисляет загрузку по capacity counters."""
        return cls(
            active=Fraction(
                shard.active_runs,
                shard.limits.max_active,
            ),
            pending=Fraction(
                shard.pending_runs,
                shard.limits.max_pending_admission,
            ),
            outstanding=Fraction(
                shard.outstanding_runs,
                shard.limits.max_outstanding,
            ),
        )


@dataclass(frozen=True, slots=True)
class CapacityRebalancePlan:
    """Описывает запланированный перенос ёмкости."""

    transfer: CapacityTransfer

    source_pressure: ShardPressure

    target_pressure: ShardPressure


@dataclass(frozen=True, slots=True)
class CapacityRebalancerPolicy:
    """Определяет безопасное перераспределение capacity."""

    config: CapacityRebalancerConfig = CapacityRebalancerConfig()

    @property
    def target_threshold(self) -> Fraction:
        """Возвращает порог высокой нагрузки."""
        return Fraction(
            self.config.target_pressure_percent,
            100,
        )

    def _donor_floor(
        self,
        *,
        usage: int,
        minimum: int,
    ) -> int:
        """Вычисляет безопасную нижнюю границу лимита."""
        if usage == 0:
            return minimum

        numerator = usage * 100

        denominator = self.config.donor_pressure_percent

        if denominator == 0:
            return MAX_INT32

        required_capacity = (numerator + denominator - 1) // denominator

        return max(
            minimum,
            required_capacity,
        )

    def _available_transfer(
        self,
        *,
        limit: int,
        usage: int,
        minimum: int,
        maximum_transfer: int,
    ) -> int:
        """Возвращает количество безопасно доступных слотов."""
        floor = self._donor_floor(
            usage=usage,
            minimum=minimum,
        )

        return min(
            maximum_transfer,
            max(0, limit - floor),
        )

    def _required_increase(
        self,
        *,
        usage: int,
        limit: int,
    ) -> int:
        """Рассчитывает увеличение лимита для снижения нагрузки."""
        numerator = usage * 100

        denominator = self.config.target_pressure_percent

        desired_limit = (numerator + denominator - 1) // denominator

        return max(
            1,
            desired_limit - limit,
        )

    def plan(
        self,
        topology: CapacityTopology,
    ) -> CapacityRebalancePlan | None:
        """Выбирает безопасное перераспределение ресурсов."""
        pressures = {
            shard.shard_id: ShardPressure.from_shard(shard) for shard in topology.shards
        }

        targets = sorted(
            (
                shard
                for shard in topology.shards
                if (pressures[shard.shard_id].maximum >= self.target_threshold)
            ),
            key=lambda shard: (
                -pressures[shard.shard_id].maximum,
                shard.shard_id.value,
            ),
        )

        donors = sorted(
            (
                shard
                for shard in topology.shards
                if (pressures[shard.shard_id].maximum <= self.donor_threshold)
            ),
            key=lambda shard: (
                pressures[shard.shard_id].maximum,
                shard.shard_id.value,
            ),
        )

        for target in targets:
            for source in donors:
                result = self.plan_transfer(
                    source=source,
                    target=target,
                )

                if result is not None:
                    return result

        return None

    def plan_transfer(
        self,
        *,
        source: ShardCapacitySnapshot,
        target: ShardCapacitySnapshot,
    ) -> CapacityRebalancePlan | None:
        """Формирует допустимый перенос между двумя шардами."""
        if source.shard_id == target.shard_id:
            return None

        source_pressure = ShardPressure.from_shard(source)

        target_pressure = ShardPressure.from_shard(target)

        if source_pressure.maximum > self.donor_threshold:
            return None

        if target_pressure.maximum < self.target_threshold:
            return None

        available_active = self._available_transfer(
            limit=source.limits.max_active,
            usage=source.active_runs,
            minimum=self.config.min_active_capacity,
            maximum_transfer=self.config.max_active_transfer,
        )

        available_pending = self._available_transfer(
            limit=source.limits.max_pending_admission,
            usage=source.pending_runs,
            minimum=self.config.min_pending_capacity,
            maximum_transfer=self.config.max_pending_transfer,
        )

        available_outstanding = self._available_transfer(
            limit=source.limits.max_outstanding,
            usage=source.outstanding_runs,
            minimum=self.config.min_outstanding_capacity,
            maximum_transfer=self.config.max_outstanding_transfer,
        )

        active_slots = 0

        pending_slots = 0

        outstanding_slots = 0

        # Увеличиваем только те ресурсы,
        # которые действительно испытывают нагрузку.
        if target_pressure.active >= self.target_threshold:
            active_slots = min(
                available_active,
                self._required_increase(
                    usage=target.active_runs,
                    limit=target.limits.max_active,
                ),
            )

        if target_pressure.pending >= self.target_threshold:
            pending_slots = min(
                available_pending,
                self._required_increase(
                    usage=target.pending_runs,
                    limit=target.limits.max_pending_admission,
                ),
            )

        if target_pressure.outstanding >= self.target_threshold:
            outstanding_slots = min(
                available_outstanding,
                self._required_increase(
                    usage=target.outstanding_runs,
                    limit=target.limits.max_outstanding,
                ),
            )

        # После переноса active и pending limits
        # не должны превышать outstanding limit получателя.
        required_outstanding = max(
            0,
            target.limits.max_active + active_slots - target.limits.max_outstanding,
            target.limits.max_pending_admission
            + pending_slots
            - target.limits.max_outstanding,
        )

        outstanding_slots = max(
            outstanding_slots,
            required_outstanding,
        )

        # Ограничиваем outstanding transfer так,
        # чтобы лимиты донора оставались согласованными.
        source_outstanding_headroom = source.limits.max_outstanding - max(
            source.limits.max_active - active_slots,
            source.limits.max_pending_admission - pending_slots,
            self.config.min_outstanding_capacity,
        )

        outstanding_slots = min(
            outstanding_slots,
            available_outstanding,
            max(0, source_outstanding_headroom),
        )

        if outstanding_slots < required_outstanding:
            # Уменьшаем перенос, если outstanding capacity
            # недостаточна для увеличения других лимитов.
            active_slots = min(
                active_slots,
                max(
                    0,
                    target.limits.max_outstanding
                    + outstanding_slots
                    - target.limits.max_active,
                ),
            )

            pending_slots = min(
                pending_slots,
                max(
                    0,
                    target.limits.max_outstanding
                    + outstanding_slots
                    - target.limits.max_pending_admission,
                ),
            )

            # Повторно учитываем ограничения донора
            # после уменьшения active и pending transfer.
            outstanding_slots = min(
                outstanding_slots,
                max(
                    0,
                    source.limits.max_outstanding
                    - max(
                        source.limits.max_active - active_slots,
                        source.limits.max_pending_admission - pending_slots,
                        self.config.min_outstanding_capacity,
                    ),
                ),
            )

        if not any(
            (
                active_slots,
                pending_slots,
                outstanding_slots,
            )
        ):
            return None

        transfer = CapacityTransfer(
            source_shard_id=source.shard_id,
            target_shard_id=target.shard_id,
            active_slots=active_slots,
            pending_slots=pending_slots,
            outstanding_slots=outstanding_slots,
        )

        # Используем существующую политику V3-03
        # как окончательную проверку инвариантов.
        try:
            CapacityTransferPolicy.apply(
                source=source,
                target=target,
                transfer=transfer,
            )

        except CapacityLimitError:
            return None

        return CapacityRebalancePlan(
            transfer=transfer,
            source_pressure=source_pressure,
            target_pressure=target_pressure,
        )

    @property
    def donor_threshold(self) -> Fraction:
        """Возвращает максимальную нагрузку донора."""
        return Fraction(
            self.config.donor_pressure_percent,
            100,
        )
