from typing import Protocol

from src.domain.research.capacity import (
    CapacityLimits,
    CapacityOperation,
    CapacityPair,
)


class CapacityRepositoryPort(Protocol):
    """Интерфейс транзакционного управления capacity."""

    async def lock_admission(self) -> None:
        """Блокирует глобальную ёмкость для admission."""
        ...

    async def reserve(
        self,
        *,
        tenant_id: int,
        limits: CapacityLimits,
        weight: int = 1,
    ) -> CapacityPair:
        """Резервирует pending slot для нового исследования."""
        ...

    async def change(
        self,
        *,
        tenant_id: int,
        operation: CapacityOperation,
    ) -> CapacityPair:
        """Изменяет счётчики существующего tenant."""
        ...
