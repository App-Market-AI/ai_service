from sqlalchemy import select, true

from src.domain.research.capacity import (
    CapacityInvariantError,
    CapacityLimits,
    CapacitySnapshot,
)
from src.domain.tenant.capacity_rebalancer import (
    CapacityRebalancePlan,
    CapacityRebalancerPolicy,
)
from src.domain.tenant.shard_capacity import (
    CapacityTopology,
    CapacityTransferPolicy,
    ShardCapacitySnapshot,
    ShardCount,
    ShardID,
)
from src.infrastructure.postgres.models import (
    AiCapacityShard,
    AiCapacityTopology,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)


class CapacityRebalancerRepository(BaseRepository):
    """Управляет перераспределением лимитов PostgreSQL."""

    @staticmethod
    def _snapshot(
        row: AiCapacityShard,
    ) -> ShardCapacitySnapshot:
        """Преобразует строку шарда в доменный snapshot."""
        return ShardCapacitySnapshot(
            shard_id=ShardID(row.shard_id),
            capacity=CapacitySnapshot(
                limits=CapacityLimits(
                    max_active=row.max_active,
                    max_pending_admission=(row.max_pending_admission),
                    max_outstanding=row.max_outstanding,
                ),
                pending_runs=row.pending_runs,
                active_runs=row.active_runs,
            ),
        )

    @staticmethod
    def _update_limits(
        row: AiCapacityShard,
        snapshot: ShardCapacitySnapshot,
    ) -> None:
        """Обновляет только выделенные лимиты шарда."""
        row.max_active = snapshot.limits.max_active

        row.max_pending_admission = snapshot.limits.max_pending_admission

        row.max_outstanding = snapshot.limits.max_outstanding

    async def apply(
        self,
        *,
        plan: CapacityRebalancePlan,
        policy: CapacityRebalancerPolicy,
    ) -> CapacityRebalancePlan | None:
        """Атомарно переносит лимиты между двумя шардами."""
        self._require_transaction()

        if self._session.in_nested_transaction():
            raise RuntimeError("Nested rebalancing transactions are unsupported")

        locked_rows: dict[int, AiCapacityShard] = {}

        # Блокируем шарды строго по возрастанию ID.
        for shard_id in plan.transfer.lock_order:
            locked_rows[shard_id.value] = await self._lock_shard(shard_id)

        source_row = locked_rows[plan.transfer.source_shard_id.value]

        target_row = locked_rows[plan.transfer.target_shard_id.value]

        source = self._snapshot(source_row)

        target = self._snapshot(target_row)

        # За время ожидания блокировок могли измениться
        # counters и лимиты обоих шардов.
        actual_plan = policy.plan_transfer(
            source=source,
            target=target,
        )

        if actual_plan is None:
            return None

        result = CapacityTransferPolicy.apply(
            source=source,
            target=target,
            transfer=actual_plan.transfer,
        )

        self._update_limits(
            source_row,
            result.source,
        )

        self._update_limits(
            target_row,
            result.target,
        )

        await self._session.flush()

        return actual_plan

    async def get_topology(
        self,
    ) -> CapacityTopology:
        """Читает topology и capacity shards одним запросом."""
        self._require_transaction()

        statement = (
            select(
                AiCapacityTopology,
                AiCapacityShard,
            )
            .select_from(AiCapacityTopology)
            .join(
                AiCapacityShard,
                true(),
            )
            .where(
                AiCapacityTopology.singleton_id == 1,
            )
            .order_by(
                AiCapacityShard.shard_id,
            )
            .execution_options(
                populate_existing=True,
            )
        )

        rows = (await self._session.execute(statement)).all()

        if not rows:
            raise CapacityInvariantError("Capacity topology is missing")

        topology = rows[0][0]

        return CapacityTopology(
            global_limits=CapacityLimits(
                max_active=topology.max_active,
                max_pending_admission=(topology.max_pending_admission),
                max_outstanding=topology.max_outstanding,
            ),
            shard_count=ShardCount(
                topology.shard_count,
            ),
            shards=tuple(self._snapshot(shard) for _, shard in rows),
        )

    async def _lock_shard(
        self,
        shard_id: ShardID,
    ) -> AiCapacityShard:
        """Блокирует конкретный capacity shard."""
        statement = (
            select(AiCapacityShard)
            .where(
                AiCapacityShard.shard_id == shard_id.value,
            )
            .with_for_update()
            .execution_options(
                populate_existing=True,
            )
        )

        result = await self._session.execute(
            statement,
        )

        row = result.scalar_one_or_none()

        if row is None:
            raise CapacityInvariantError("Capacity shard is missing")

        return row
