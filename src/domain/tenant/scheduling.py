from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from enum import IntEnum
from uuid import UUID

from src.domain.research.capacity import (
    MAX_INT32,
    CapacitySnapshot,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.models import ResearchRun
from src.domain.research.validation import (
    MAX_INT64,
    validate_aware_datetime,
    validate_integer,
    validate_uuid,
)

TOKENS_PER_COST_UNIT = 10_000

VRUNTIME_QUANTUM = Decimal("0.000000000001")

VRUNTIME_MAX = Decimal("9999999999999999.999999999999")

DECIMAL_PRECISION = 50


class SchedulingPriority(IntEnum):
    """Базовый приоритет аналитического исследования."""

    LOW = 0
    NORMAL = 1
    HIGH = 2


@dataclass(frozen=True, slots=True)
class TenantWeight:
    """Вес tenant при справедливом распределении ресурсов."""

    value: int = 1

    def __post_init__(self) -> None:
        """Проверяет допустимый диапазон веса."""
        validate_integer(
            self.value,
            field_name="tenant_weight",
            minimum=1,
            maximum=10,
        )


@dataclass(frozen=True, slots=True)
class SchedulingCost:
    """Оценочная стоимость назначения исследования."""

    max_total_tokens: int

    def __post_init__(self) -> None:
        """Проверяет допустимый token budget."""
        validate_integer(
            self.max_total_tokens,
            field_name="max_total_tokens",
            minimum=0,
            maximum=MAX_INT64,
        )

    @property
    def units(self) -> int:
        """Вычисляет количество условных единиц стоимости."""
        return max(
            1,
            (self.max_total_tokens + TOKENS_PER_COST_UNIT - 1) // TOKENS_PER_COST_UNIT,
        )

    @classmethod
    def from_run(
        cls,
        run: ResearchRun,
    ) -> SchedulingCost:
        """Получает стоимость из сохранённых лимитов Run."""
        return cls(
            max_total_tokens=(run.request.effective_limits.max_total_tokens),
        )


@dataclass(frozen=True, slots=True)
class VirtualRuntime:
    """Виртуальное время tenant для fair-share scheduling."""

    value: Decimal = Decimal(0)

    def __post_init__(self) -> None:
        """Проверяет диапазон и точность virtual runtime."""
        if not isinstance(self.value, Decimal):
            raise ValueError("Invalid virtual runtime type")  # noqa: TRY004

        if not self.value.is_finite() or self.value < 0 or self.value > VRUNTIME_MAX:
            raise ValueError("Invalid virtual runtime")

        with localcontext(
            Context(
                prec=DECIMAL_PRECISION,
                rounding=ROUND_HALF_UP,
            ),
        ):
            normalized = self.value.quantize(
                VRUNTIME_QUANTUM,
            )

        if normalized != self.value:
            raise ValueError("Virtual runtime exceeds supported precision")

        object.__setattr__(
            self,
            "value",
            normalized,
        )

    def charge(
        self,
        *,
        cost: SchedulingCost,
        weight: TenantWeight,
    ) -> VirtualRuntime:
        """Учитывает стоимость успешно назначенного Run."""
        if not isinstance(cost, SchedulingCost):
            raise ValueError("Invalid scheduling cost")  # noqa: TRY004

        if not isinstance(weight, TenantWeight):
            raise ValueError("Invalid tenant weight")  # noqa: TRY004

        with localcontext(
            Context(
                prec=DECIMAL_PRECISION,
                rounding=ROUND_HALF_UP,
            ),
        ):
            increment = (Decimal(cost.units) / Decimal(weight.value)).quantize(
                VRUNTIME_QUANTUM,
            )

            updated = self.value + increment

        return VirtualRuntime(
            value=updated,
        )

    def clamp_idle_credit(
        self,
        *,
        reference: VirtualRuntime,
        max_credit: Decimal,
    ) -> VirtualRuntime:
        """Ограничивает накопленное преимущество idle tenant."""
        if not isinstance(reference, VirtualRuntime):
            raise ValueError("Invalid runtime reference")  # noqa: TRY004

        credit = VirtualRuntime(
            value=max_credit,
        )

        with localcontext(
            Context(
                prec=DECIMAL_PRECISION,
                rounding=ROUND_HALF_UP,
            ),
        ):
            minimum_runtime = max(
                Decimal(0),
                reference.value - credit.value,
            )

            updated = max(
                self.value,
                minimum_runtime,
            )

        return VirtualRuntime(
            value=updated,
        )


@dataclass(frozen=True, slots=True)
class SchedulingCandidate:
    """Исследование, рассматриваемое для назначения Worker."""

    run_id: UUID

    tenant_id: int

    status: ResearchStatus

    created_at: datetime

    available_at: datetime

    deadline_at: datetime

    cost: SchedulingCost

    attempt: int = 0

    cancel_requested: bool = False

    priority: SchedulingPriority = SchedulingPriority.NORMAL

    def __post_init__(self) -> None:
        """Проверяет инварианты кандидата."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        validate_integer(
            self.tenant_id,
            field_name="tenant_id",
            minimum=1,
            maximum=MAX_INT64,
        )

        validate_integer(
            self.attempt,
            field_name="attempt",
            minimum=0,
            maximum=MAX_INT32,
        )

        if not isinstance(
            self.status,
            ResearchStatus,
        ):
            raise ValueError("Invalid research status")  # noqa: TRY004

        if not isinstance(
            self.priority,
            SchedulingPriority,
        ):
            raise ValueError("Invalid scheduling priority")  # noqa: TRY004

        if not isinstance(
            self.cost,
            SchedulingCost,
        ):
            raise ValueError("Invalid scheduling cost")  # noqa: TRY004

        if type(self.cancel_requested) is not bool:
            raise ValueError("Invalid cancellation state")

        for field_name, value in (
            ("created_at", self.created_at),
            ("available_at", self.available_at),
            ("deadline_at", self.deadline_at),
        ):
            validate_aware_datetime(
                value,
                field_name,
            )

            object.__setattr__(
                self,
                field_name,
                value.astimezone(UTC),
            )

        if self.available_at < self.created_at:
            raise ValueError("Available time precedes creation time")

        if self.deadline_at <= self.created_at:
            raise ValueError("Deadline must follow creation time")

    @classmethod
    def from_run(
        cls,
        run: ResearchRun,
        *,
        priority: SchedulingPriority = (SchedulingPriority.NORMAL),
    ) -> SchedulingCandidate:
        """Создаёт облегчённый snapshot исследования."""
        return cls(
            run_id=run.run_id,
            tenant_id=run.tenant_id,
            status=run.status,
            created_at=run.created_at,
            available_at=run.available_at,
            deadline_at=run.deadline_at,
            cost=SchedulingCost.from_run(run),
            attempt=run.attempt,
            cancel_requested=run.cancel_requested,
            priority=priority,
        )

    def is_eligible(
        self,
        *,
        now: datetime,
        max_attempts: int,
    ) -> bool:
        """Проверяет возможность назначения исследования."""
        validate_aware_datetime(
            now,
            "now",
        )

        validate_integer(
            max_attempts,
            field_name="max_attempts",
            minimum=1,
            maximum=MAX_INT32,
        )

        now = now.astimezone(UTC)

        return (
            self.status == ResearchStatus.ACCEPTED
            and self.available_at <= now
            and now < self.deadline_at
            and not self.cancel_requested
            and self.attempt < max_attempts
        )


@dataclass(frozen=True, slots=True)
class TenantSchedulingState:
    """Состояние tenant для справедливого планирования."""

    tenant_id: int

    capacity: CapacitySnapshot

    weight: TenantWeight

    virtual_runtime: VirtualRuntime

    def __post_init__(self) -> None:
        """Проверяет корректность состояния tenant."""
        validate_integer(
            self.tenant_id,
            field_name="tenant_id",
            minimum=1,
            maximum=MAX_INT64,
        )

        if not isinstance(
            self.capacity,
            CapacitySnapshot,
        ):
            raise ValueError("Invalid tenant capacity")  # noqa: TRY004

        if not isinstance(
            self.weight,
            TenantWeight,
        ):
            raise ValueError("Invalid tenant weight")  # noqa: TRY004

        if not isinstance(
            self.virtual_runtime,
            VirtualRuntime,
        ):
            raise ValueError("Invalid virtual runtime")  # noqa: TRY004

    @property
    def can_claim(self) -> bool:
        """Проверяет наличие доступного активного слота."""
        return self.capacity.can_claim


@dataclass(frozen=True, slots=True)
class AgingPolicy:
    """Повышает приоритет долго ожидающих исследований."""

    interval_seconds: int = 30

    def __post_init__(self) -> None:
        """Проверяет интервал повышения приоритета."""
        validate_integer(
            self.interval_seconds,
            field_name="aging_interval_seconds",
            minimum=1,
            maximum=MAX_INT32,
        )

    def effective_priority(
        self,
        candidate: SchedulingCandidate,
        *,
        now: datetime,
    ) -> SchedulingPriority:
        """Вычисляет эффективный приоритет исследования."""
        validate_aware_datetime(
            now,
            "now",
        )

        waiting_time = max(
            timedelta(0),
            now.astimezone(UTC) - candidate.available_at,
        )

        aging_steps = waiting_time // timedelta(
            seconds=self.interval_seconds,
        )

        effective_value = min(
            int(SchedulingPriority.HIGH),
            int(candidate.priority) + aging_steps,
        )

        return SchedulingPriority(
            effective_value,
        )


@dataclass(frozen=True, slots=True)
class SchedulingDecision:
    """Результат выбора следующего исследования."""

    tenant: TenantSchedulingState

    candidate: SchedulingCandidate

    effective_priority: SchedulingPriority

    next_virtual_runtime: VirtualRuntime

    @property
    def cost_units(self) -> int:
        """Возвращает стоимость выбранного назначения."""
        return self.candidate.cost.units


@dataclass(frozen=True, slots=True)
class FairShareSchedulingPolicy:
    """Определяет справедливый порядок назначения Run."""

    aging: AgingPolicy = AgingPolicy()

    max_attempts: int = 3

    def __post_init__(self) -> None:
        """Проверяет конфигурацию scheduling policy."""
        if not isinstance(
            self.aging,
            AgingPolicy,
        ):
            raise ValueError("Invalid aging policy")  # noqa: TRY004

        validate_integer(
            self.max_attempts,
            field_name="max_attempts",
            minimum=1,
            maximum=MAX_INT32,
        )

    @staticmethod
    def tenant_sort_key(
        tenant: TenantSchedulingState,
    ) -> tuple[Decimal, int]:
        """Определяет порядок выбора tenant."""
        return (
            tenant.virtual_runtime.value,
            tenant.tenant_id,
        )

    def candidate_sort_key(
        self,
        candidate: SchedulingCandidate,
        *,
        now: datetime,
    ) -> tuple[int, datetime, datetime, int]:
        """Определяет порядок Run внутри tenant."""
        effective_priority = self.aging.effective_priority(
            candidate,
            now=now,
        )

        return (
            -int(effective_priority),
            candidate.available_at,
            candidate.created_at,
            candidate.run_id.int,
        )

    def select(
        self,
        *,
        scope_capacity: CapacitySnapshot,
        tenants: Iterable[TenantSchedulingState],
        candidates: Iterable[SchedulingCandidate],
        now: datetime,
    ) -> SchedulingDecision | None:
        """Выбирает Run в пределах одной области capacity."""
        validate_aware_datetime(
            now,
            "now",
        )

        now = now.astimezone(UTC)

        # Проверяем свободную ёмкость шарда или глобальной очереди.
        if not scope_capacity.can_claim:
            return None

        eligible_tenants: dict[
            int,
            TenantSchedulingState,
        ] = {}

        seen_tenants: set[int] = set()

        # Выбираем tenants с доступными активными слотами.
        for tenant in tenants:
            if tenant.tenant_id in seen_tenants:
                raise ValueError("Duplicate scheduling tenant")

            seen_tenants.add(
                tenant.tenant_id,
            )

            if tenant.can_claim:
                eligible_tenants[tenant.tenant_id] = tenant

        if not eligible_tenants:
            return None

        best_candidates: dict[
            int,
            SchedulingCandidate,
        ] = {}

        best_candidate_keys: dict[
            int,
            tuple[int, datetime, datetime, int],
        ] = {}

        seen_runs: set[UUID] = set()

        # Определяем лучший доступный Run для каждого tenant.
        for candidate in candidates:
            if candidate.run_id in seen_runs:
                raise ValueError("Duplicate scheduling candidate")

            seen_runs.add(
                candidate.run_id,
            )

            tenant_id = candidate.tenant_id

            if tenant_id not in eligible_tenants:
                continue

            if not candidate.is_eligible(
                now=now,
                max_attempts=self.max_attempts,
            ):
                continue

            candidate_key = self.candidate_sort_key(
                candidate,
                now=now,
            )

            current_key = best_candidate_keys.get(
                tenant_id,
            )

            if current_key is None or candidate_key < current_key:
                best_candidates[tenant_id] = candidate

                best_candidate_keys[tenant_id] = candidate_key

        if not best_candidates:
            return None

        # Выбираем tenant с минимальным virtual runtime.
        selected_tenant = min(
            (eligible_tenants[tenant_id] for tenant_id in best_candidates),
            key=self.tenant_sort_key,
        )

        selected_candidate = best_candidates[selected_tenant.tenant_id]

        next_virtual_runtime = selected_tenant.virtual_runtime.charge(
            cost=selected_candidate.cost,
            weight=selected_tenant.weight,
        )

        return SchedulingDecision(
            tenant=selected_tenant,
            candidate=selected_candidate,
            effective_priority=(
                self.aging.effective_priority(
                    selected_candidate,
                    now=now,
                )
            ),
            next_virtual_runtime=next_virtual_runtime,
        )
