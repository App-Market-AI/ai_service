from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.ports.research_repository import (
    ExistingResearch,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.identity import ResearchIdentity
from src.domain.research.models import ResearchRun
from src.domain.research.persistence_errors import (
    ResearchConcurrentUpdateError,
    ResearchDataIntegrityError,
    ResearchDuplicateRequestError,
)
from src.domain.research.policies import (
    LeaseLostError,
    ResearchLifecyclePolicy,
)
from src.infrastructure.postgres.error_mapping import (
    is_research_duplicate_request,
)
from src.infrastructure.postgres.mappers.research import (
    ResearchMapper,
)
from src.infrastructure.postgres.models import (
    AiResearchRun,
    AiRunLease,
    AiRunResult,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)
from src.infrastructure.postgres.repositories.worker_lease import (
    WorkerLeaseRepository,
)


class ResearchRepository(BaseRepository):
    """Асинхронный Repository аналитических исследований."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        retention_days: int = 30,
    ) -> None:
        super().__init__(session)

        if retention_days <= 0:
            raise ValueError("Invalid retention period")

        self._retention_days = retention_days

        self._worker_leases = WorkerLeaseRepository(
            session,
        )

    async def _load_result(
        self,
        run_id: UUID,
    ) -> AiRunResult | None:
        """Загружает итоговый результат исследования."""
        statement = (
            select(AiRunResult)
            .where(
                AiRunResult.run_id == run_id,
            )
            .execution_options(
                populate_existing=True,
            )
        )

        result = await self._session.execute(
            statement,
        )

        return result.scalar_one_or_none()

    async def database_now(self) -> datetime:
        """Возвращает фактическое текущее время PostgreSQL."""
        self._require_transaction()

        result = await self._session.execute(select(func.clock_timestamp()))

        return cast(
            datetime,
            result.scalar_one(),
        )

    async def _load_locked_snapshot(
        self, row: AiResearchRun, lock_lease: bool = True
    ) -> ResearchRun:
        """Восстанавливает snapshot заблокированного исследования."""
        self._require_locked_run(
            row.run_id,
        )

        lease_row = (
            await self._worker_leases.get_for_update(row.run_id)
            if lock_lease
            else await self._worker_leases.get(row.run_id)
        )

        result_row = await self._load_result(
            row.run_id,
        )

        return ResearchMapper.to_domain(
            row,
            result_row,
            lease_row=lease_row,
        )

    async def create(
        self,
        run: ResearchRun,
    ) -> None:
        """Создаёт новый ACCEPTED Run."""
        self._require_transaction()

        if run.status != ResearchStatus.ACCEPTED:
            raise ResearchDataIntegrityError("New research must be accepted")

        if run.event_seq != 1 or run.attempt != 0 or run.fence != 0:
            raise ResearchDataIntegrityError("Invalid initial research state")

        row = ResearchMapper.to_orm(
            run,
            retention_days=self._retention_days,
        )

        self._session.add(row)

        try:
            await self._session.flush()
        except IntegrityError as exc:
            if is_research_duplicate_request(exc):
                raise ResearchDuplicateRequestError(
                    "Research request already exists"
                ) from exc

            raise

        # Вставленная строка принадлежит текущей транзакции.
        self._register_locked_run(run.run_id)

    async def find_by_request_id(
        self,
        *,
        tenant_id: int,
        request_id: UUID,
    ) -> ExistingResearch | None:
        """Находит существующий ключ идемпотентности."""
        self._require_transaction()

        statement = select(
            AiResearchRun.run_id,
            AiResearchRun.request_id,
            AiResearchRun.tenant_id,
            AiResearchRun.user_id,
            AiResearchRun.payload_hash,
            AiResearchRun.payload_schema_version,
            AiResearchRun.status,
        ).where(
            AiResearchRun.tenant_id == tenant_id,
            AiResearchRun.request_id == request_id,
        )

        result = await self._session.execute(
            statement,
        )

        row = result.one_or_none()

        if row is None:
            return None

        return ExistingResearch(
            run_id=row.run_id,
            request_id=row.request_id,
            identity=ResearchIdentity(
                tenant_id=row.tenant_id,
                user_id=row.user_id,
            ),
            payload_hash=bytes(row.payload_hash),
            payload_schema_version=row.payload_schema_version,
            status=row.status.value,
        )

    async def get(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
    ) -> ResearchRun | None:
        """Возвращает согласованный snapshot владельцу Run."""
        self._require_transaction()

        statement = (
            select(
                AiResearchRun,
                AiRunLease,
                AiRunResult,
            )
            .select_from(AiResearchRun)
            .outerjoin(
                AiRunLease,
                AiRunLease.run_id == AiResearchRun.run_id,
            )
            .outerjoin(
                AiRunResult,
                AiRunResult.run_id == AiResearchRun.run_id,
            )
            .where(
                AiResearchRun.run_id == run_id,
                AiResearchRun.tenant_id == identity.tenant_id,
                AiResearchRun.user_id == identity.user_id,
            )
            .execution_options(
                populate_existing=True,
            )
        )

        result = await self._session.execute(
            statement,
        )

        record = result.one_or_none()

        if record is None:
            return None

        run_row, lease_row, result_row = record

        return ResearchMapper.to_domain(
            run_row,
            result_row,
            lease_row=lease_row,
        )

    async def get_for_update(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
    ) -> ResearchRun | None:
        """Блокирует принадлежащий пользователю Run."""
        self._require_transaction()

        statement = (
            select(AiResearchRun)
            .where(
                AiResearchRun.run_id == run_id,
                AiResearchRun.tenant_id == identity.tenant_id,
                AiResearchRun.user_id == identity.user_id,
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

        self._register_locked_run(
            run_id,
        )

        return await self._load_locked_snapshot(
            row,
            lock_lease=False,
        )

    async def get_for_worker_update(
        self,
        *,
        run_id: UUID,
        tenant_id: int,
        worker_id: str,
        fence: int,
    ) -> ResearchRun:
        """Блокирует Run и проверяет право Worker на запись."""
        self._require_transaction()

        statement = (
            select(AiResearchRun)
            .where(
                AiResearchRun.run_id == run_id,
                AiResearchRun.tenant_id == tenant_id,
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
            raise LeaseLostError("Research lease is unavailable")

        # LeaseRepository требует зарегистрированный parent lock.
        self._register_locked_run(
            run_id,
        )

        try:
            run = await self._load_locked_snapshot(
                row,
                lock_lease=True,
            )

            # Время читаем после получения всех блокировок.
            now = await self.database_now()

            ResearchLifecyclePolicy.ensure_lease(
                run,
                worker_id=worker_id,
                fence=fence,
                now=now,
            )

        except BaseException:
            # Не оставляем доступ к дочерним операциям
            # после неуспешной авторизации Worker.
            self._unregister_locked_run(
                run_id,
            )

            raise

        return run

    async def _sync_worker_lease(
        self,
        *,
        row: AiResearchRun,
        current_lease: AiRunLease | None,
        previous: ResearchRun,
        updated: ResearchRun,
        now: datetime,
    ) -> None:
        """Синхронизирует Lease с изменением состояния Run."""
        self._require_locked_run(
            row.run_id,
        )

        desired_lease = updated.lease

        if updated.status != ResearchStatus.RUNNING:
            if desired_lease is not None:
                raise ResearchDataIntegrityError(
                    "Non-running research cannot have lease"
                )

            if current_lease is not None:
                await self._worker_leases.delete(
                    current_lease,
                )

            return

        if desired_lease is None:
            raise ResearchDataIntegrityError("Running research requires lease")

        if desired_lease.fence != updated.fence:
            raise ResearchDataIntegrityError(
                "Lease fence does not match research fence"
            )

        if current_lease is None:
            if previous.status != ResearchStatus.ACCEPTED:
                raise ResearchDataIntegrityError("New lease requires accepted research")

            if updated.attempt != previous.attempt + 1:
                raise ResearchDataIntegrityError("Invalid research attempt transition")

            if updated.fence != previous.fence + 1:
                raise ResearchDataIntegrityError(
                    "Invalid fencing generation transition"
                )

            await self._worker_leases.create(
                run=row,
                lease=desired_lease,
                heartbeat_at=now,
            )

            return

        if (
            current_lease.worker_id != desired_lease.worker_id
            or current_lease.fence != desired_lease.fence
        ):
            raise ResearchDataIntegrityError(
                "Existing lease ownership cannot be replaced"
            )

        if current_lease.lease_until == desired_lease.expires_at:
            return

        await self._worker_leases.extend(
            row=current_lease,
            worker_id=desired_lease.worker_id,
            fence=desired_lease.fence,
            expires_at=desired_lease.expires_at,
            deadline_at=row.deadline_at,
            now=now,
        )

    async def update(
        self,
        *,
        previous: ResearchRun,
        updated: ResearchRun,
    ) -> None:
        """Обновляет состояние заблокированного Run."""
        self._require_locked_run(
            previous.run_id,
        )

        if previous.run_id != updated.run_id:
            raise ResearchDataIntegrityError("Research identifier cannot change")

        if previous.request != updated.request:
            raise ResearchDataIntegrityError("Research request cannot change")

        if (
            previous.created_at != updated.created_at
            or previous.deadline_at != updated.deadline_at
            or previous.graph_version != updated.graph_version
            or (previous.state_schema_version != updated.state_schema_version)
            or (previous.model_policy_version != updated.model_policy_version)
        ):
            raise ResearchDataIntegrityError("Immutable research attributes changed")

        if previous.status.is_terminal:
            if previous != updated:
                raise ResearchDataIntegrityError("Terminal research cannot be updated")

            return

        if not (previous.event_seq <= updated.event_seq <= previous.event_seq + 1):
            raise ResearchDataIntegrityError(
                "Invalid research event sequence transition"
            )

        statement = (
            select(AiResearchRun)
            .where(
                AiResearchRun.run_id == previous.run_id,
                AiResearchRun.tenant_id == previous.tenant_id,
                AiResearchRun.user_id == previous.user_id,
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
            raise ResearchConcurrentUpdateError("Research is unavailable")

        lease_changed = previous.lease != updated.lease

        current_lease = (
            await self._worker_leases.get_for_update(
                previous.run_id,
            )
            if lease_changed
            else await self._worker_leases.get(
                previous.run_id,
            )
        )

        current_result = await self._load_result(
            previous.run_id,
        )

        current = ResearchMapper.to_domain(
            row,
            current_result,
            lease_row=current_lease,
        )

        if current != previous:
            raise ResearchConcurrentUpdateError("Research snapshot changed")

        # Новое поколение появляется только при Claim.
        is_claim = (
            previous.status == ResearchStatus.ACCEPTED
            and updated.status == ResearchStatus.RUNNING
        )

        if not is_claim and (
            updated.fence != previous.fence or updated.attempt != previous.attempt
        ):
            raise ResearchDataIntegrityError(
                "Research generation cannot change outside claim"
            )

        now = await self.database_now()

        # До изменения ORM проверяем основные
        # инварианты нового состояния.
        if updated.status == ResearchStatus.RUNNING:
            if updated.lease is None:
                raise ResearchDataIntegrityError("Running research requires lease")

            if updated.lease.expires_at > updated.deadline_at:
                raise ResearchDataIntegrityError("Lease exceeds research deadline")

            if is_claim and not updated.lease.is_active(now):
                raise LeaseLostError("New research lease has expired")

        ResearchMapper.apply_mutable_state(
            row,
            updated,
            retention_days=self._retention_days,
        )

        await self._sync_worker_lease(
            row=row,
            current_lease=current_lease,
            previous=previous,
            updated=updated,
            now=now,
        )

        await self._session.flush()
