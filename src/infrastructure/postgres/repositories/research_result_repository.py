import json

from sqlalchemy import select

from src.domain.research.enums import ResearchStatus
from src.domain.research.models import ResearchRun
from src.domain.research.persistence_errors import (
    ResearchDataIntegrityError,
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


class ResearchResultRepository(BaseRepository):
    """Сохраняет неизменяемый терминальный результат."""

    async def save(
        self,
        run: ResearchRun,
    ) -> None:
        """Создаёт terminal Answer и Usage snapshot."""
        self._require_locked_run(run.run_id)

        if not run.status.is_terminal or run.result is None or run.finished_at is None:
            raise ResearchDataIntegrityError("Terminal research is required")

        parent = await self._session.scalar(
            select(AiResearchRun).where(
                AiResearchRun.run_id == run.run_id,
                AiResearchRun.tenant_id == run.tenant_id,
                AiResearchRun.user_id == run.user_id,
            )
        )

        if parent is None:
            raise ResearchDataIntegrityError("Parent research is unavailable")

        if (
            parent.status != run.status
            or parent.event_seq != run.event_seq
            or parent.usage_version != run.budget.usage.usage_version
        ):
            raise ResearchDataIntegrityError("Terminal research snapshot mismatch")

        answer = (
            json.loads(run.result.answer_json)
            if run.result.answer_json is not None
            else None
        )

        if run.status == ResearchStatus.SUCCEEDED:
            if not isinstance(answer, dict):
                raise ResearchDataIntegrityError("Succeeded research requires Answer")

        elif answer is not None:
            raise ResearchDataIntegrityError("Failed research cannot contain Answer")

        usage = ResearchMapper.usage_to_dict(
            run.budget,
        )

        row = AiRunResult(
            run_id=run.run_id,
            answer=answer,
            usage=usage,
            warnings=list(run.result.warnings),
            usage_version=(run.budget.usage.usage_version),
            created_at=run.finished_at,
            finalized_at=run.finished_at,
        )

        self._session.add(row)

        await self._session.flush()
