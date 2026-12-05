from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    AsyncSessionTransaction,
)

from src.domain.research.capacity import (
    CapacityInvariantError,
    CapacityLimits,
    CapacityOperation,
    CapacitySnapshot,
)
from src.domain.research.persistence_errors import (
    ResearchLockRequiredError,
    ResearchTransactionRequiredError,
)
from src.domain.tenant.admission_policy import (
    AdmissionPolicy,
)
from src.domain.tenant.shard_capacity import (
    ShardCapacityPair,
    ShardCapacityPolicy,
    ShardCapacitySnapshot,
    ShardCount,
    ShardID,
    TenantCapacitySnapshot,
    TenantShardMapping,
)
from src.infrastructure.postgres.models import (
    AiCapacityShard,
    AiCapacityTopology,
    AiTenantCapacity,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)


@dataclass(frozen=True, slots=True)
class LockedShardCapacity:
    """Строки capacity, заблокированные текущей транзакцией."""

    shard_row: AiCapacityShard

    tenant_row: AiTenantCapacity

    transaction: AsyncSessionTransaction


class CapacityRepository(BaseRepository):
    """Управляет shard и tenant capacity внутри транзакции."""

    def __init__(
        self,
        session: AsyncSession,
    ) -> None:
        super().__init__(session)

        self._transaction: AsyncSessionTransaction | None = None

        self._mapping: TenantShardMapping | None = None

        self._locked_shards: dict[
            int,
            AiCapacityShard,
        ] = {}

        self._locked_tenants: dict[
            int,
            AiTenantCapacity,
        ] = {}

    @staticmethod
    def _snapshot(
        row: AiCapacityShard | AiTenantCapacity,
    ) -> CapacitySnapshot:
        """Преобразует ORM-строку в доменный snapshot."""
        return CapacitySnapshot(
            limits=CapacityLimits(
                max_active=row.max_active,
                max_pending_admission=(row.max_pending_admission),
                max_outstanding=(row.max_outstanding),
            ),
            pending_runs=row.pending_runs,
            active_runs=row.active_runs,
        )

    def _get_transaction(
        self,
    ) -> AsyncSessionTransaction:
        """Возвращает текущую активную транзакцию."""
        self._require_transaction()

        transaction = self._session.get_transaction()

        if transaction is None:
            raise ResearchTransactionRequiredError(
                "Capacity transaction is unavailable"
            )

        if self._session.in_nested_transaction():
            raise ResearchTransactionRequiredError(
                "Nested capacity transactions are unsupported"
            )

        if self._transaction is not transaction:
            self._transaction = transaction

            self._mapping = None

            self._locked_shards.clear()

            self._locked_tenants.clear()

        return transaction

    def _require_locked_capacity(
        self,
        locked: LockedShardCapacity,
    ) -> None:
        """Проверяет принадлежность handle текущей транзакции."""
        transaction = self._get_transaction()

        if locked.transaction is not transaction:
            raise ResearchLockRequiredError(
                "Capacity lock belongs to another transaction"
            )

        shard = self._locked_shards.get(
            locked.shard_row.shard_id,
        )

        tenant = self._locked_tenants.get(
            locked.tenant_row.tenant_id,
        )

        if shard is not locked.shard_row or tenant is not locked.tenant_row:
            raise ResearchLockRequiredError("Capacity rows are not locked")

        if locked.tenant_row.shard_id != locked.shard_row.shard_id:
            raise CapacityInvariantError("Tenant shard mapping mismatch")

    async def _get_mapping(
        self,
    ) -> TenantShardMapping:
        """Загружает постоянную topology из PostgreSQL."""
        self._get_transaction()

        if self._mapping is not None:
            return self._mapping

        statement = select(
            AiCapacityTopology.shard_count,
        ).where(
            AiCapacityTopology.singleton_id == 1,
        )

        result = await self._session.execute(
            statement,
        )

        shard_count = result.scalar_one_or_none()

        if shard_count is None:
            raise CapacityInvariantError("Capacity topology is missing")

        self._mapping = TenantShardMapping(
            shard_count=ShardCount(
                shard_count,
            ),
        )

        return self._mapping

    async def _lock_tenant(
        self,
        *,
        tenant_id: int,
        shard_id: ShardID,
    ) -> AiTenantCapacity | None:
        """Блокирует tenant после получения shard lock."""
        self._get_transaction()

        if shard_id.value not in self._locked_shards:
            raise ResearchLockRequiredError("Tenant lock requires shard lock")

        existing = self._locked_tenants.get(
            tenant_id,
        )

        if existing is not None:
            if existing.shard_id != shard_id.value:
                raise CapacityInvariantError("Tenant shard mapping mismatch")

            return existing

        statement = (
            select(AiTenantCapacity)
            .where(
                AiTenantCapacity.tenant_id == tenant_id,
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
            return None

        if row.shard_id != shard_id.value:
            raise CapacityInvariantError("Tenant shard mapping mismatch")

        self._locked_tenants[tenant_id] = row

        return row

    async def _create_tenant(
        self,
        *,
        tenant_id: int,
        shard_id: ShardID,
        limits: CapacityLimits,
        weight: int,
    ) -> None:
        """Создаёт capacity row нового tenant."""
        self._get_transaction()

        if shard_id.value not in self._locked_shards:
            raise ResearchLockRequiredError("Tenant initialization requires shard lock")

        mapping = await self._get_mapping()

        mapping.validate(
            tenant_id=tenant_id,
            shard_id=shard_id,
        )

        if type(weight) is not int or not 1 <= weight <= 10:
            raise ValueError("Invalid tenant weight")

        statement = (
            insert(AiTenantCapacity)
            .values(
                tenant_id=tenant_id,
                shard_id=shard_id.value,
                max_active=limits.max_active,
                max_pending_admission=(limits.max_pending_admission),
                max_outstanding=(limits.max_outstanding),
                weight=weight,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    AiTenantCapacity.tenant_id,
                ],
            )
        )

        await self._session.execute(
            statement,
        )

    def get_snapshot(
        self,
        locked: LockedShardCapacity,
    ) -> ShardCapacityPair:
        """Возвращает состояние заблокированной capacity."""
        self._require_locked_capacity(
            locked,
        )

        shard_id = ShardID(
            locked.shard_row.shard_id,
        )

        return ShardCapacityPair(
            shard=ShardCapacitySnapshot(
                shard_id=shard_id,
                capacity=self._snapshot(
                    locked.shard_row,
                ),
            ),
            tenant=TenantCapacitySnapshot(
                tenant_id=(locked.tenant_row.tenant_id),
                shard_id=ShardID(
                    locked.tenant_row.shard_id,
                ),
                capacity=self._snapshot(
                    locked.tenant_row,
                ),
            ),
        )

    async def lock_pair(
        self,
        *,
        tenant_id: int,
        initial_limits: CapacityLimits | None = None,
        initial_weight: int = 1,
    ) -> LockedShardCapacity:
        """Блокирует shard и tenant в установленном порядке."""
        transaction = self._get_transaction()

        shard_id = await self.resolve_shard(
            tenant_id,
        )

        shard_row = await self.lock_shard(
            shard_id,
        )

        tenant_row = await self._lock_tenant(
            tenant_id=tenant_id,
            shard_id=shard_id,
        )

        if tenant_row is None:
            if initial_limits is None:
                raise CapacityInvariantError("Tenant capacity row is missing")

            await self._create_tenant(
                tenant_id=tenant_id,
                shard_id=shard_id,
                limits=initial_limits,
                weight=initial_weight,
            )

            tenant_row = await self._lock_tenant(
                tenant_id=tenant_id,
                shard_id=shard_id,
            )

            if tenant_row is None:
                raise CapacityInvariantError("Failed to initialize tenant capacity")

        return LockedShardCapacity(
            shard_row=shard_row,
            tenant_row=tenant_row,
            transaction=transaction,
        )

    async def resolve_shard(
        self,
        tenant_id: int,
    ) -> ShardID:
        """Определяет shard указанного tenant."""
        mapping = await self._get_mapping()

        return mapping.resolve(
            tenant_id,
        )

    async def lock_shard(
        self,
        shard_id: ShardID,
    ) -> AiCapacityShard:
        """Блокирует capacity row указанного шарда."""
        self._get_transaction()

        mapping = await self._get_mapping()

        if not mapping.shard_count.contains(
            shard_id,
        ):
            raise CapacityInvariantError("Unknown capacity shard")

        existing = self._locked_shards.get(
            shard_id.value,
        )

        if existing is not None:
            return existing

        # Обычная capacity transaction работает
        # только с одним shard.
        if self._locked_shards:
            raise ResearchLockRequiredError(
                "Multiple shard locks require dedicated operation"
            )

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
            raise CapacityInvariantError("Capacity shard row is missing")

        self._locked_shards[shard_id.value] = row

        return row

    async def apply(
        self,
        locked: LockedShardCapacity,
        operation: CapacityOperation,
    ) -> ShardCapacityPair:
        """Изменяет shard и tenant counters атомарно."""
        self._require_locked_capacity(
            locked,
        )

        if operation == CapacityOperation.ADMIT:
            AdmissionPolicy.ensure_tenant_eligible(
                locked.tenant_row.admission_enabled,
            )

        current = self.get_snapshot(
            locked,
        )

        # Сначала проверяем обе доменные модели.
        updated = ShardCapacityPolicy.apply(
            current,
            operation,
        )

        # Изменяем ORM только после успешной
        # проверки всех capacity invariants.
        locked.shard_row.pending_runs = updated.shard.pending_runs

        locked.shard_row.active_runs = updated.shard.active_runs

        locked.tenant_row.pending_runs = updated.tenant.capacity.pending_runs

        locked.tenant_row.active_runs = updated.tenant.capacity.active_runs

        # Отправляем SQL UPDATE без COMMIT.
        await self._session.flush()

        return updated

    async def lock_admission(
        self,
        *,
        tenant_id: int,
    ) -> None:
        """Сериализует admission внутри tenant shard."""
        shard_id = await self.resolve_shard(
            tenant_id,
        )

        await self.lock_shard(
            shard_id,
        )

    async def reserve(
        self,
        *,
        tenant_id: int,
        limits: CapacityLimits,
        weight: int = 1,
    ) -> ShardCapacityPair:
        """Резервирует pending slot нового исследования."""
        locked = await self.lock_pair(
            tenant_id=tenant_id,
            initial_limits=limits,
            initial_weight=weight,
        )

        return await self.apply(
            locked,
            CapacityOperation.ADMIT,
        )

    async def change(
        self,
        *,
        tenant_id: int,
        operation: CapacityOperation,
    ) -> ShardCapacityPair:
        """Изменяет counters существующего tenant."""
        locked = await self.lock_pair(
            tenant_id=tenant_id,
        )

        return await self.apply(
            locked,
            operation,
        )

    async def set_admission_enabled(
        self,
        *,
        tenant_id: int,
        enabled: bool,
        initial_limits: CapacityLimits,
        initial_weight: int = 1,
    ) -> None:
        """Изменяет возможность приёма новых исследований."""
        if type(enabled) is not bool:
            raise ValueError("Invalid admission state")

        locked = await self.lock_pair(
            tenant_id=tenant_id,
            initial_limits=initial_limits,
            initial_weight=initial_weight,
        )

        locked.tenant_row.admission_enabled = enabled

        await self._session.flush()
