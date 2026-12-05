import asyncio

from src.application.ports.unit_of_work import (
    UnitOfWorkFactoryPort,
)
from src.domain.tenant.capacity_rebalancer import (
    CapacityRebalancePlan,
    CapacityRebalancerPolicy,
)


class CapacityRebalancerService:
    """Выполняет один цикл перераспределения capacity."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactoryPort,
        policy: CapacityRebalancerPolicy,
        timeout_seconds: float = 3.0,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("Invalid rebalancer timeout")

        self._uow_factory = uow_factory

        self._policy = policy

        self._timeout_seconds = timeout_seconds

    async def execute(
        self,
    ) -> CapacityRebalancePlan | None:
        """Выполняет один транзакционный цикл перераспределения."""
        async with asyncio.timeout(
            self._timeout_seconds,
        ):
            async with self._uow_factory() as uow:
                topology = await uow.capacity_rebalancer.get_topology()

                plan = self._policy.plan(topology)

                if plan is None:
                    return None

                result = await uow.capacity_rebalancer.apply(
                    plan=plan,
                    policy=self._policy,
                )

                if result is None:
                    return None

                await uow.commit()

                return result
