from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Final
from uuid import UUID

MAX_TENANT_WEIGHT: Final[int] = 10
TOKENS_PER_COST_UNIT: Final[int] = 10_000

VRUNTIME_QUANTUM: Final[Decimal] = Decimal("0.000000000001")

MAX_VRUNTIME: Final[Decimal] = Decimal("9999999999999999.999999999999")


@dataclass(frozen=True, slots=True)
class FairSharePolicy:
    """Определяет правила справедливого распределения выполнения."""

    idle_credit: Decimal = Decimal(5)

    def __post_init__(self) -> None:
        """Проверяет настройки планировщика."""
        self._validate_vruntime(self.idle_credit)

    @staticmethod
    def _validate_vruntime(value: Decimal) -> None:
        """Проверяет диапазон значения виртуального времени."""
        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or value < 0
            or value > MAX_VRUNTIME
        ):
            raise ValueError("Invalid virtual runtime")

    @staticmethod
    def cost_units(max_total_tokens: int) -> int:
        """Вычисляет стоимость исследования в scheduler units."""
        if (
            type(max_total_tokens) is not int
            or max_total_tokens < 0
            or max_total_tokens > 2**63 - 1
        ):
            raise ValueError("Invalid maximum token count")

        return max(
            1,
            (max_total_tokens + TOKENS_PER_COST_UNIT - 1) // TOKENS_PER_COST_UNIT,
        )

    @classmethod
    def charge(
        cls,
        *,
        max_total_tokens: int,
        weight: int,
    ) -> Decimal:
        """Вычисляет увеличение virtual runtime после claim."""
        if type(weight) is not int or not 1 <= weight <= MAX_TENANT_WEIGHT:
            raise ValueError("Invalid tenant weight")

        units = cls.cost_units(
            max_total_tokens,
        )

        with localcontext() as context:
            context.prec = 40

            return (Decimal(units) / Decimal(weight)).quantize(
                VRUNTIME_QUANTUM,
                rounding=ROUND_HALF_UP,
            )

    def effective_vruntime(
        self,
        *,
        current: Decimal,
        reference: Decimal,
    ) -> Decimal:
        """Ограничивает преимущество tenant после простоя."""
        self._validate_vruntime(current)
        self._validate_vruntime(reference)

        with localcontext() as context:
            context.prec = 40

            result = max(
                current,
                reference - self.idle_credit,
                Decimal(0),
            )

            return result.quantize(
                VRUNTIME_QUANTUM,
                rounding=ROUND_HALF_UP,
            )

    def after_claim(
        self,
        *,
        current: Decimal,
        reference: Decimal,
        max_total_tokens: int,
        weight: int,
    ) -> Decimal:
        """Вычисляет новое виртуальное время успешного claim."""
        effective = self.effective_vruntime(
            current=current,
            reference=reference,
        )

        charge = self.charge(
            max_total_tokens=max_total_tokens,
            weight=weight,
        )

        with localcontext() as context:
            context.prec = 40

            result = effective + charge

            self._validate_vruntime(result)

            return result.quantize(
                VRUNTIME_QUANTUM,
                rounding=ROUND_HALF_UP,
            )


@dataclass(frozen=True, slots=True)
class SchedulerCandidate:
    """Представляет предварительно выбранное исследование."""

    run_id: UUID

    tenant_id: int

    shard_id: int

    weight: int

    virtual_runtime: Decimal

    scheduler_vruntime: Decimal

    effective_virtual_runtime: Decimal

    max_total_tokens: int

    attempt: int

    available_at: datetime

    created_at: datetime

    deadline_at: datetime

    selected_at: datetime


@dataclass(frozen=True, slots=True)
class SchedulerPolicy:
    """Определяет правила доступности исследований."""

    max_attempts: int = 3

    aging_seconds: int = 30

    idle_credit: Decimal = Decimal(5)

    def __post_init__(self) -> None:
        """Проверяет параметры планировщика."""
        if (
            type(self.max_attempts) is not int
            or not 1 <= self.max_attempts <= 2**31 - 1
        ):
            raise ValueError("Invalid maximum research attempts")

        if (
            type(self.aging_seconds) is not int
            or not 1 <= self.aging_seconds <= 2**31 - 1
        ):
            raise ValueError("Invalid scheduler aging interval")

        FairSharePolicy(
            idle_credit=self.idle_credit,
        )

    def effective_priority(
        self,
        *,
        available_at: datetime,
        now: datetime,
    ) -> int:
        """Вычисляет приоритет исследования с учётом ожидания."""
        if available_at.utcoffset() is None or now.utcoffset() is None:
            raise ValueError("Scheduler timestamps must be timezone-aware")

        elapsed = now - available_at

        return (
            max(
                0,
                elapsed.days * 86400 + elapsed.seconds,
            )
            // self.aging_seconds
        )


@dataclass(frozen=True, slots=True)
class SchedulerAccounting:
    """Содержит обновлённые значения виртуального времени."""

    tenant_vruntime: Decimal

    shard_vruntime: Decimal


def calculate_scheduler_accounting(
    *,
    fair_share: FairSharePolicy,
    tenant_vruntime: Decimal,
    shard_vruntime: Decimal,
    min_competing_vruntime: Decimal | None,
    max_total_tokens: int,
    weight: int,
) -> SchedulerAccounting:
    """Вычисляет fair-share accounting успешного назначения."""
    updated_tenant = fair_share.after_claim(
        current=tenant_vruntime,
        reference=shard_vruntime,
        max_total_tokens=max_total_tokens,
        weight=weight,
    )

    if min_competing_vruntime is None:
        reference = updated_tenant

    else:
        competing = fair_share.effective_vruntime(
            current=min_competing_vruntime,
            reference=shard_vruntime,
        )

        reference = min(
            updated_tenant,
            competing,
        )

    return SchedulerAccounting(
        tenant_vruntime=updated_tenant,
        shard_vruntime=max(
            shard_vruntime,
            reference,
        ),
    )
