from typing import Protocol

from src.domain.research.capacity import (
    CapacityLimits,
    CapacityOperation,
)
from src.domain.tenant.shard_capacity import (
    ShardCapacityPair,
)


class CapacityRepositoryPort(Protocol):
    """Интерфейс транзакционного управления capacity."""

    async def lock_admission(
        self,
        *,
        tenant_id: int,
    ) -> None:
        """Блокирует capacity shard указанного tenant."""
        ...

    async def reserve(
        self,
        *,
        tenant_id: int,
        limits: CapacityLimits,
        weight: int = 1,
    ) -> ShardCapacityPair:
        """Резервирует pending slot нового исследования."""
        ...

    async def change(
        self,
        *,
        tenant_id: int,
        operation: CapacityOperation,
    ) -> ShardCapacityPair:
        """Изменяет счётчики существующего tenant."""
        ...
