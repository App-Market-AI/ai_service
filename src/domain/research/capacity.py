from dataclasses import dataclass, replace
from enum import StrEnum

MAX_INT32 = 2**31 - 1


class CapacityOperation(StrEnum):
    """Операции изменения ёмкости Research Registry."""

    ADMIT = "admit"
    CLAIM = "claim"
    RELEASE_PENDING = "release_pending"
    RELEASE_ACTIVE = "release_active"
    REQUEUE = "requeue"


class CapacityLimitError(RuntimeError):
    """Запрошенная операция превышает capacity limits."""


class CapacityInvariantError(RuntimeError):
    """Обнаружено некорректное состояние capacity."""


@dataclass(frozen=True, slots=True)
class CapacityLimits:
    """Ограничения доступной ёмкости."""

    max_active: int
    max_pending_admission: int
    max_outstanding: int

    def __post_init__(self) -> None:
        """Проверяет допустимость ограничений."""
        for value in (
            self.max_active,
            self.max_pending_admission,
            self.max_outstanding,
        ):
            if type(value) is not int or not 1 <= value <= MAX_INT32:
                raise ValueError("Invalid capacity limit")

        if self.max_active > self.max_outstanding:
            raise ValueError("Active limit exceeds outstanding limit")

        if self.max_pending_admission > self.max_outstanding:
            raise ValueError("Admission limit exceeds outstanding limit")


@dataclass(frozen=True, slots=True)
class CapacitySnapshot:
    """Неизменяемое состояние capacity counters."""

    limits: CapacityLimits

    pending_runs: int = 0
    active_runs: int = 0

    def __post_init__(self) -> None:
        """Проверяет инварианты счётчиков."""
        if not isinstance(self.limits, CapacityLimits):
            raise ValueError("Invalid capacity limits")  # noqa: TRY004

        for value in (
            self.pending_runs,
            self.active_runs,
        ):
            if type(value) is not int or not 0 <= value <= MAX_INT32:
                raise CapacityInvariantError("Invalid capacity counter")

        if self.active_runs > self.limits.max_active:
            raise CapacityInvariantError("Active capacity exceeded")

        if self.outstanding_runs > self.limits.max_outstanding:
            raise CapacityInvariantError("Outstanding capacity exceeded")

    @property
    def outstanding_runs(self) -> int:
        """Возвращает количество незавершённых Run."""
        return self.pending_runs + self.active_runs

    @property
    def can_admit(self) -> bool:
        """Проверяет возможность принять новое исследование."""
        return (
            self.pending_runs < self.limits.max_pending_admission
            and self.outstanding_runs < self.limits.max_outstanding
        )

    @property
    def can_claim(self) -> bool:
        """Проверяет доступность активного слота."""
        return self.pending_runs > 0 and self.active_runs < self.limits.max_active


@dataclass(frozen=True, slots=True)
class CapacityPair:
    """Объединяет глобальную и tenant capacity."""

    tenant_id: int

    global_capacity: CapacitySnapshot

    tenant_capacity: CapacitySnapshot

    def __post_init__(self) -> None:
        """Проверяет согласованность глобальных счётчиков."""
        if type(self.tenant_id) is not int or not 1 <= self.tenant_id <= 2**63 - 1:
            raise ValueError("Invalid tenant ID")

        if self.tenant_capacity.pending_runs > self.global_capacity.pending_runs:
            raise CapacityInvariantError("Tenant pending exceeds global pending")

        if self.tenant_capacity.active_runs > self.global_capacity.active_runs:
            raise CapacityInvariantError("Tenant active exceeds global active")


class CapacityPolicy:
    """Определяет допустимые изменения capacity counters."""

    @staticmethod
    def apply(
        capacity: CapacitySnapshot,
        operation: CapacityOperation,
    ) -> CapacitySnapshot:
        """Возвращает новое состояние после операции."""
        match operation:
            case CapacityOperation.ADMIT:
                if not capacity.can_admit:
                    raise CapacityLimitError("Admission capacity exhausted")

                return replace(
                    capacity,
                    pending_runs=capacity.pending_runs + 1,
                )

            case CapacityOperation.CLAIM:
                if capacity.pending_runs <= 0:
                    raise CapacityInvariantError("No pending run to claim")

                if not capacity.can_claim:
                    raise CapacityLimitError("Active capacity exhausted")

                return replace(
                    capacity,
                    pending_runs=capacity.pending_runs - 1,
                    active_runs=capacity.active_runs + 1,
                )

            case CapacityOperation.RELEASE_PENDING:
                if capacity.pending_runs <= 0:
                    raise CapacityInvariantError("No pending slot to release")

                return replace(
                    capacity,
                    pending_runs=capacity.pending_runs - 1,
                )

            case CapacityOperation.RELEASE_ACTIVE:
                if capacity.active_runs <= 0:
                    raise CapacityInvariantError("No active slot to release")

                return replace(
                    capacity,
                    active_runs=capacity.active_runs - 1,
                )

            case CapacityOperation.REQUEUE:
                if capacity.active_runs <= 0:
                    raise CapacityInvariantError("No active run to requeue")

                # Recovery уже принятого исследования
                # не применяет pending admission threshold.
                return replace(
                    capacity,
                    active_runs=capacity.active_runs - 1,
                    pending_runs=capacity.pending_runs + 1,
                )

            case _:
                raise ValueError("Invalid capacity operation")

    @classmethod
    def apply_pair(
        cls,
        capacity: CapacityPair,
        operation: CapacityOperation,
    ) -> CapacityPair:
        """Проверяет одновременно global и tenant capacity."""
        updated_global = cls.apply(
            capacity.global_capacity,
            operation,
        )

        updated_tenant = cls.apply(
            capacity.tenant_capacity,
            operation,
        )

        return CapacityPair(
            tenant_id=capacity.tenant_id,
            global_capacity=updated_global,
            tenant_capacity=updated_tenant,
        )
