from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from src.domain.research.capacity import (
    CapacityInvariantError,
    CapacityLimits,
    CapacityOperation,
    CapacityPair,
    CapacityPolicy,
    CapacitySnapshot,
)
from src.domain.tenant.admission_policy import (
    AdmissionPolicy,
)
from src.infrastructure.postgres.models import (
    AiGlobalCapacity,
    AiTenantCapacity,
)
from src.infrastructure.postgres.repositories.base import BaseRepository


@dataclass(frozen=True, slots=True)
class LockedCapacity:
    """ORM-строки capacity, заблокированные текущей транзакцией."""

    global_row: AiGlobalCapacity
    tenant_row: AiTenantCapacity


class CapacityRepository(BaseRepository):
    """Управляет capacity в транзакции вызывающего кода."""

    def _require_transaction(self) -> None:
        """Проверяет наличие открытой транзакции."""
        if not self._session.in_transaction():
            raise RuntimeError("Capacity operation requires active transaction")

    async def lock_global(self) -> AiGlobalCapacity:
        """Блокирует единственную глобальную capacity row."""
        self._require_transaction()

        statement = (
            select(AiGlobalCapacity)
            .where(AiGlobalCapacity.singleton_id == 1)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        result = await self._session.execute(statement)

        row = result.scalar_one_or_none()

        if row is None:
            raise CapacityInvariantError("Global capacity row is missing")

        return row

    async def _lock_tenant(
        self,
        tenant_id: int,
    ) -> AiTenantCapacity | None:
        """Блокирует capacity row конкретного tenant."""
        self._require_transaction()

        statement = (
            select(AiTenantCapacity)
            .where(
                AiTenantCapacity.tenant_id == tenant_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        result = await self._session.execute(statement)

        return result.scalar_one_or_none()

    async def _create_tenant(
        self,
        *,
        tenant_id: int,
        limits: CapacityLimits,
        weight: int,
    ) -> None:
        """Создаёт отсутствующую capacity row tenant."""
        self._require_transaction()

        if type(tenant_id) is not int or not 1 <= tenant_id <= 2**63 - 1:
            raise ValueError("Invalid tenant ID")

        if type(weight) is not int or not 1 <= weight <= 10:
            raise ValueError("Invalid tenant weight")

        statement = (
            insert(AiTenantCapacity)
            .values(
                tenant_id=tenant_id,
                max_active=limits.max_active,
                max_pending_admission=(limits.max_pending_admission),
                max_outstanding=limits.max_outstanding,
                weight=weight,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    AiTenantCapacity.tenant_id,
                ],
            )
        )

        await self._session.execute(statement)

    async def lock_pair(
        self,
        *,
        tenant_id: int,
        initial_limits: CapacityLimits | None = None,
        initial_weight: int = 1,
    ) -> LockedCapacity:
        """Блокирует global и tenant в установленном порядке."""
        self._require_transaction()

        if type(tenant_id) is not int or not 1 <= tenant_id <= 2**63 - 1:
            raise ValueError("Invalid tenant ID")

        # Порядок блокировок нельзя изменять.
        global_row = await self.lock_global()

        tenant_row = await self._lock_tenant(
            tenant_id,
        )

        if tenant_row is None:
            if initial_limits is None:
                raise CapacityInvariantError("Tenant capacity row is missing")

            await self._create_tenant(
                tenant_id=tenant_id,
                limits=initial_limits,
                weight=initial_weight,
            )

            tenant_row = await self._lock_tenant(
                tenant_id,
            )

            if tenant_row is None:
                raise CapacityInvariantError("Failed to initialize tenant capacity")

        return LockedCapacity(
            global_row=global_row,
            tenant_row=tenant_row,
        )

    @staticmethod
    def _snapshot(
        row: AiGlobalCapacity | AiTenantCapacity,
    ) -> CapacitySnapshot:
        """Преобразует ORM-строку в доменный snapshot."""
        return CapacitySnapshot(
            limits=CapacityLimits(
                max_active=row.max_active,
                max_pending_admission=(row.max_pending_admission),
                max_outstanding=row.max_outstanding,
            ),
            pending_runs=row.pending_runs,
            active_runs=row.active_runs,
        )

    async def lock_admission(self) -> None:
        """Блокирует глобальную ёмкость для admission."""
        await self.lock_global()

    def get_snapshot(
        self,
        locked: LockedCapacity,
    ) -> CapacityPair:
        """Возвращает состояние заблокированных строк."""
        self._require_transaction()

        return CapacityPair(
            tenant_id=locked.tenant_row.tenant_id,
            global_capacity=self._snapshot(
                locked.global_row,
            ),
            tenant_capacity=self._snapshot(
                locked.tenant_row,
            ),
        )

    async def apply(
        self,
        locked: LockedCapacity,
        operation: CapacityOperation,
    ) -> CapacityPair:
        """Изменяет счётчики в текущей транзакции."""
        self._require_transaction()

        if operation == CapacityOperation.ADMIT:
            AdmissionPolicy.ensure_tenant_eligible(
                locked.tenant_row.admission_enabled,
            )

        current = self.get_snapshot(locked)

        # Сначала проверяем обе политики.
        updated = CapacityPolicy.apply_pair(
            current,
            operation,
        )

        # Изменяем ORM-строки только после успешной проверки.
        locked.global_row.pending_runs = updated.global_capacity.pending_runs

        locked.global_row.active_runs = updated.global_capacity.active_runs

        locked.tenant_row.pending_runs = updated.tenant_capacity.pending_runs

        locked.tenant_row.active_runs = updated.tenant_capacity.active_runs

        # Отправляем UPDATE в PostgreSQL, но не выполняем COMMIT.
        await self._session.flush()

        return updated

    async def reserve(
        self,
        *,
        tenant_id: int,
        limits: CapacityLimits,
        weight: int = 1,
    ) -> CapacityPair:
        """Резервирует pending slot для нового Run."""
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
    ) -> CapacityPair:
        """Изменяет capacity counters существующего tenant."""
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
        """Изменяет доступность приёма новых исследований."""
        if type(enabled) is not bool:
            raise ValueError("Invalid admission state")  # pyright: ignore[reportUnreachable]

        locked = await self.lock_pair(
            tenant_id=tenant_id,
            initial_limits=initial_limits,
            initial_weight=initial_weight,
        )

        locked.tenant_row.admission_enabled = enabled

        await self._session.flush()
