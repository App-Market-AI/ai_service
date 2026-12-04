from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select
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
)
from src.domain.research.policies import (
    LeaseLostError,
    ResearchLifecyclePolicy,
)
from src.infrastructure.postgres.mappers.research import (
    ResearchMapper,
)
from src.infrastructure.postgres.models import (
    AiResearchRun,
    AiRunResult,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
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

    async def _load_result(
        self,
        run_id: UUID,
    ) -> AiRunResult | None:
        """Загружает итоговый результат исследования."""
        statement = (
            select(AiRunResult)
            .where(AiRunResult.run_id == run_id)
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

        await self._session.flush()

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
            payload_schema_version=(row.payload_schema_version),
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
                AiRunResult,
            )
            .outerjoin(
                AiRunResult,
                AiRunResult.run_id == AiResearchRun.run_id,
            )
            .where(
                AiResearchRun.run_id == run_id,
                AiResearchRun.tenant_id == (identity.tenant_id),
                AiResearchRun.user_id == (identity.user_id),
            )
            .execution_options(
                populate_existing=True,
            )
        )

        result = await self._session.execute(
            statement,
        )

        row = result.one_or_none()

        if row is None:
            return None

        run_row, result_row = row

        return ResearchMapper.to_domain(
            run_row,
            result_row,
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
                AiResearchRun.tenant_id == (identity.tenant_id),
                AiResearchRun.user_id == (identity.user_id),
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

        self._register_locked_run(run_id)

        result_row = await self._load_result(
            run_id,
        )

        return ResearchMapper.to_domain(
            row,
            result_row,
        )

    async def get_for_worker_update(
        self,
        *,
        run_id: UUID,
        tenant_id: int,
        worker_id: str,
        fence: int,
    ) -> ResearchRun:
        """Блокирует Run и проверяет Worker Lease."""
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

        result_row = await self._load_result(
            run_id,
        )

        run = ResearchMapper.to_domain(
            row,
            result_row,
        )

        # Время читаем после получения row lock.
        now = await self.database_now()

        ResearchLifecyclePolicy.ensure_lease(
            run,
            worker_id=worker_id,
            fence=fence,
            now=now,
        )

        self._register_locked_run(run_id)

        return run

    async def update(
        self,
        *,
        previous: ResearchRun,
        updated: ResearchRun,
    ) -> None:
        """Обновляет состояние заблокированного Run."""
        self._require_locked_run(previous.run_id)

        if previous.run_id != updated.run_id:
            raise ResearchDataIntegrityError("Research identifier cannot change")

        if previous.request != updated.request:
            raise ResearchDataIntegrityError("Research request cannot change")

        if (
            previous.created_at != updated.created_at
            or previous.deadline_at != updated.deadline_at
            or previous.graph_version != updated.graph_version
            or previous.state_schema_version != updated.state_schema_version
            or previous.model_policy_version != updated.model_policy_version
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

        current_result = await self._load_result(
            previous.run_id,
        )

        current = ResearchMapper.to_domain(
            row,
            current_result,
        )

        if current != previous:
            raise ResearchConcurrentUpdateError("Research snapshot changed")

        ResearchMapper.apply_mutable_state(
            row,
            updated,
            retention_days=self._retention_days,
        )

        await self._session.flush()
