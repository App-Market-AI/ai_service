import os

import pytest
from sqlalchemy import text

from src.domain.tenant.capacity_rebalancer import (
    CapacityRebalancerPolicy,
)
from src.infrastructure.postgres.repositories.capacity_rebalancer import (
    CapacityRebalancerRepository,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_CAPACITY_REBALANCER_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


async def overload_shard(
    session_factory,
    *,
    shard_id: int = 5,
) -> None:
    """Подготавливает синтетическую нагрузку шарда."""
    async with session_factory.begin() as session:
        await session.execute(
            text(
                """
                UPDATE ai_capacity_shard
                SET active_runs = max_active
                WHERE shard_id = :shard_id
                """
            ),
            {"shard_id": shard_id},
        )


async def test_rebalancer_updates_limits(
    shard_session_factory,
):
    """Атомарно перераспределяет лимиты двух шардов."""
    await overload_shard(
        shard_session_factory,
    )

    policy = CapacityRebalancerPolicy()

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        topology = await repository.get_topology()

        plan = policy.plan(topology)

        assert plan is not None

        result = await repository.apply(
            plan=plan,
            policy=policy,
        )

        assert result is not None

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        updated = await repository.get_topology()

    source = updated.get_shard(
        result.transfer.source_shard_id,
    )

    target = updated.get_shard(
        result.transfer.target_shard_id,
    )

    assert source.limits.max_active == 22

    assert target.limits.max_active == 28

    assert target.active_runs == 25

    assert updated.global_limits.max_active == 200


async def test_rebalancer_rollback(
    shard_session_factory,
):
    """Откатывает изменение обоих шардов."""
    await overload_shard(
        shard_session_factory,
    )

    policy = CapacityRebalancerPolicy()

    async with shard_session_factory() as session:
        await session.begin()

        repository = CapacityRebalancerRepository(session)

        before = await repository.get_topology()

        plan = policy.plan(before)

        assert plan is not None

        result = await repository.apply(
            plan=plan,
            policy=policy,
        )

        assert result is not None

        await session.rollback()

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        after = await repository.get_topology()

    assert before == after


async def test_rebalancer_revalidates_stale_plan(
    shard_session_factory,
):
    """Повторно проверяет нагрузку после блокировки."""
    await overload_shard(
        shard_session_factory,
    )

    policy = CapacityRebalancerPolicy()

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        topology = await repository.get_topology()

        plan = policy.plan(topology)

        assert plan is not None

    async with shard_session_factory.begin() as session:
        await session.execute(
            text(
                """
                UPDATE ai_capacity_shard
                SET active_runs = 0
                WHERE shard_id = :shard_id
                """
            ),
            {
                "shard_id": (plan.transfer.target_shard_id.value),
            },
        )

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        result = await repository.apply(
            plan=plan,
            policy=policy,
        )

        assert result is None


async def test_rebalancer_does_not_modify_counters(
    shard_session_factory,
):
    """Сохраняет фактические pending и active counters."""
    await overload_shard(
        shard_session_factory,
    )

    policy = CapacityRebalancerPolicy()

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        before = await repository.get_topology()

        plan = policy.plan(before)

        assert plan is not None

        result = await repository.apply(
            plan=plan,
            policy=policy,
        )

        assert result is not None

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        after = await repository.get_topology()

    before_counters = {
        shard.shard_id: (
            shard.pending_runs,
            shard.active_runs,
        )
        for shard in before.shards
    }

    after_counters = {
        shard.shard_id: (
            shard.pending_runs,
            shard.active_runs,
        )
        for shard in after.shards
    }

    assert before_counters == after_counters


async def test_concurrent_rebalancing_preserves_limits(
    shard_session_factory,
):
    """Проверяет сохранение ёмкости при конкурентных переносах."""
    import asyncio

    await overload_shard(
        shard_session_factory,
    )

    policy = CapacityRebalancerPolicy()

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        topology = await repository.get_topology()

        plan = policy.plan(topology)

        assert plan is not None

    async def apply_transfer():
        """Выполняет перенос в независимой транзакции."""
        async with shard_session_factory.begin() as session:
            repository = CapacityRebalancerRepository(session)

            return await repository.apply(
                plan=plan,
                policy=policy,
            )

    results = await asyncio.wait_for(
        asyncio.gather(
            apply_transfer(),
            apply_transfer(),
        ),
        timeout=5,
    )

    assert sum(result is not None for result in results) == 1

    async with shard_session_factory.begin() as session:
        repository = CapacityRebalancerRepository(session)

        updated = await repository.get_topology()

    assert updated.global_limits.max_active == 200
