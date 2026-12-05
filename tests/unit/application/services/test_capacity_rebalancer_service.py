from unittest.mock import AsyncMock, MagicMock

import pytest

from src.application.services.capacity_rebalancer import (
    CapacityRebalancerService,
)


@pytest.fixture
def uow():
    """Создаёт mock Unit of Work."""
    instance = MagicMock()

    instance.__aenter__ = AsyncMock(
        return_value=instance,
    )

    instance.__aexit__ = AsyncMock(
        return_value=False,
    )

    instance.commit = AsyncMock()

    instance.capacity_rebalancer.get_topology = AsyncMock()

    instance.capacity_rebalancer.apply = AsyncMock()

    return instance


@pytest.fixture
def policy():
    """Создаёт mock политики перераспределения."""
    return MagicMock()


@pytest.fixture
def service(uow, policy):
    """Создаёт сервис для проверки транзакционного поведения."""
    return CapacityRebalancerService(
        uow_factory=MagicMock(return_value=uow),
        policy=policy,
    )


@pytest.mark.asyncio
async def test_no_plan_does_not_commit(
    service,
    uow,
    policy,
):
    """Не выполняет commit при отсутствии переноса."""
    policy.plan.return_value = None

    assert await service.execute() is None

    uow.capacity_rebalancer.apply.assert_not_awaited()

    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_successful_transfer_commits(
    service,
    uow,
    policy,
):
    """Подтверждает транзакцию успешного переноса."""
    plan = MagicMock()

    policy.plan.return_value = plan

    uow.capacity_rebalancer.apply.return_value = plan

    assert await service.execute() is plan

    uow.capacity_rebalancer.apply.assert_awaited_once_with(
        plan=plan,
        policy=policy,
    )

    uow.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_stale_plan_does_not_commit(
    service,
    uow,
    policy,
):
    """Не подтверждает устаревший план."""
    policy.plan.return_value = MagicMock()

    uow.capacity_rebalancer.apply.return_value = None

    assert await service.execute() is None

    uow.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_repository_failure_does_not_commit(
    service,
    uow,
    policy,
):
    """Передаёт исключение внешнему Unit of Work."""
    policy.plan.return_value = MagicMock()

    uow.capacity_rebalancer.apply.side_effect = RuntimeError(
        "Database error",
    )

    with pytest.raises(
        RuntimeError,
        match="Database error",
    ):
        await service.execute()

    uow.commit.assert_not_awaited()

    uow.__aexit__.assert_awaited_once()
