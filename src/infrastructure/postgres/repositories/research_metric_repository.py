from uuid import UUID

from sqlalchemy import select

from src.domain.research.identity import ResearchIdentity
from src.domain.research.metrics import ResearchMetric
from src.domain.research.persistence_errors import (
    ResearchDataIntegrityError,
)
from src.infrastructure.postgres.models import (
    AiResearchRun,
    AiRunMetric,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)


class ResearchMetricRepository(BaseRepository):
    """Хранит фактические аналитические метрики."""

    @staticmethod
    def _to_domain(
        row: AiRunMetric,
    ) -> ResearchMetric:
        """Восстанавливает доменную аналитическую метрику."""
        try:
            return ResearchMetric(
                run_id=row.run_id,
                metric_id=row.metric_id,
                name=row.name,
                value_decimal=row.value_decimal,
                unit=row.unit,
                app_id=row.app_id,
                country=row.country,
                language=row.language,
                date_from=row.date_from,
                date_to=row.date_to,
                source_rpc=row.source_rpc,
                data_version=row.data_version,
                snapshot_id=row.snapshot_id,
                observed_at=row.observed_at,
            )

        except (ValueError, TypeError) as exc:
            raise ResearchDataIntegrityError(
                "Invalid persisted research metric"
            ) from exc

    async def add(
        self,
        metric: ResearchMetric,
    ) -> None:
        """Добавляет аналитический факт без перезаписи."""
        self._require_locked_run(metric.run_id)

        parent = await self._session.scalar(
            select(AiResearchRun).where(
                AiResearchRun.run_id == metric.run_id,
            )
        )

        if parent is None:
            raise ResearchDataIntegrityError("Parent research is unavailable")

        if parent.status.is_terminal:
            raise ResearchDataIntegrityError("Terminal research cannot receive metrics")

        row = AiRunMetric(
            run_id=metric.run_id,
            metric_id=metric.metric_id,
            name=metric.name,
            value_decimal=metric.value_decimal,
            unit=metric.unit,
            app_id=metric.app_id,
            country=metric.country,
            language=metric.language,
            date_from=metric.date_from,
            date_to=metric.date_to,
            source_rpc=metric.source_rpc,
            data_version=metric.data_version,
            snapshot_id=metric.snapshot_id,
            observed_at=metric.observed_at,
        )

        self._session.add(row)

        await self._session.flush()

    async def list_by_run(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
    ) -> tuple[ResearchMetric, ...]:
        """Возвращает аналитические факты владельцу Run."""
        self._require_transaction()

        statement = (
            select(AiRunMetric)
            .join(
                AiResearchRun,
                AiResearchRun.run_id == AiRunMetric.run_id,
            )
            .where(
                AiRunMetric.run_id == run_id,
                AiResearchRun.tenant_id == identity.tenant_id,
                AiResearchRun.user_id == identity.user_id,
            )
            .order_by(AiRunMetric.metric_id.asc())
        )

        result = await self._session.execute(
            statement,
        )

        return tuple(self._to_domain(row) for row in result.scalars().all())
