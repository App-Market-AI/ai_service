from typing import Protocol

from src.domain.tenant.capacity_rebalancer import (
    CapacityRebalancePlan,
    CapacityRebalancerPolicy,
)
from src.domain.tenant.shard_capacity import (
    CapacityTopology,
)


class CapacityRebalancerRepositoryPort(Protocol):
    """Интерфейс транзакционного перераспределения capacity."""

    async def get_topology(
        self,
    ) -> CapacityTopology:
        """Возвращает согласованный snapshot topology."""
        ...

    async def apply(
        self,
        *,
        plan: CapacityRebalancePlan,
        policy: CapacityRebalancerPolicy,
    ) -> CapacityRebalancePlan | None:
        """Повторно проверяет и сохраняет допустимый перенос."""
        ...
