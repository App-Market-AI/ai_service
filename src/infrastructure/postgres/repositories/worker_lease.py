from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.domain.research.enums import ResearchStatus
from src.domain.research.lease import ResearchLease
from src.domain.research.persistence_errors import (
    ResearchDataIntegrityError,
)
from src.domain.research.policies import LeaseLostError
from src.infrastructure.postgres.models import (
    AiResearchRun,
    AiRunLease,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)


class WorkerLeaseRepository(BaseRepository):
    """Управляет хранилищем Worker Lease внутри Research Registry."""

    def __init__(
        self,
        session: AsyncSession,
    ) -> None:
        super().__init__(session)

    async def get(
        self,
        run_id: UUID,
    ) -> AiRunLease | None:
        """Читает Lease при наличии блокировки родительского Run."""
        self._require_locked_run(run_id)

        statement = (
            select(AiRunLease)
            .where(
                AiRunLease.run_id == run_id,
            )
            .execution_options(
                populate_existing=True,
            )
        )

        result = await self._session.execute(
            statement,
        )

        return result.scalar_one_or_none()

    async def get_for_update(
        self,
        run_id: UUID,
    ) -> AiRunLease | None:
        """Блокирует Lease после блокировки родительского Run."""
        self._require_locked_run(run_id)

        statement = (
            select(AiRunLease)
            .where(
                AiRunLease.run_id == run_id,
            )
            .with_for_update()
            .execution_options(
                populate_existing=True,
            )
        )

        result = await self._session.execute(
            statement,
        )

        return result.scalar_one_or_none()

    async def create(
        self,
        *,
        run: AiResearchRun,
        lease: ResearchLease,
        heartbeat_at: datetime,
    ) -> AiRunLease:
        """Создаёт Lease нового поколения владения."""
        self._require_locked_run(
            run.run_id,
        )

        if run.status != ResearchStatus.RUNNING:
            raise ResearchDataIntegrityError("Lease requires running research")

        if lease.fence != run.fence:
            raise ResearchDataIntegrityError(
                "Lease fence does not match research fence"
            )

        if lease.expires_at > run.deadline_at:
            raise ResearchDataIntegrityError("Lease exceeds research deadline")

        if heartbeat_at >= lease.expires_at:
            raise LeaseLostError("Worker lease has expired")

        row = AiRunLease(
            run_id=run.run_id,
            worker_id=lease.worker_id,
            fence=lease.fence,
            lease_until=lease.expires_at,
            heartbeat_at=heartbeat_at,
        )

        self._session.add(row)

        await self._session.flush()

        return row

    async def extend(
        self,
        *,
        row: AiRunLease,
        worker_id: str,
        fence: int,
        expires_at: datetime,
        deadline_at: datetime,
        now: datetime,
    ) -> None:
        """Продлевает действующую Lease текущего владельца."""
        self._require_locked_run(
            row.run_id,
        )

        if row.worker_id != worker_id:
            raise LeaseLostError("Worker ownership mismatch")

        if row.fence != fence:
            raise LeaseLostError("Worker fencing token mismatch")

        if row.lease_until <= now:
            raise LeaseLostError("Worker lease has expired")

        if deadline_at <= now:
            raise LeaseLostError("Research deadline has expired")

        if not now < expires_at <= deadline_at:
            raise ResearchDataIntegrityError("Invalid lease expiration")

        if expires_at < row.lease_until:
            raise ResearchDataIntegrityError("Lease expiration cannot move backwards")

        row.lease_until = expires_at
        row.heartbeat_at = now

        await self._session.flush()

    async def delete(
        self,
        row: AiRunLease,
    ) -> None:
        """Удаляет Lease при завершении владения исследованием."""
        self._require_locked_run(
            row.run_id,
        )

        await self._session.delete(row)

        await self._session.flush()
