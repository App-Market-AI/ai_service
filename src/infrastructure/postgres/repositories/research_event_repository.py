import json
from uuid import UUID

from sqlalchemy import select

from src.domain.research.events import (
    ResearchEvent,
    ResearchEventType,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.persistence_errors import (
    ResearchDataIntegrityError,
)
from src.infrastructure.postgres.models import (
    AiResearchRun,
    AiRunEvent,
)
from src.infrastructure.postgres.repositories.base import (
    BaseRepository,
)


class ResearchEventRepository(BaseRepository):
    """Хранит упорядоченные durable события."""

    async def append(
        self,
        event: ResearchEvent,
    ) -> None:
        """Добавляет событие к заблокированному Run."""
        self._require_locked_run(event.run_id)

        current_seq = await self._session.scalar(
            select(AiResearchRun.event_seq).where(
                AiResearchRun.run_id == event.run_id,
            )
        )

        if current_seq != event.seq:
            raise ResearchDataIntegrityError("Research event sequence mismatch")

        previous_seq = await self._session.scalar(
            select(AiRunEvent.seq)
            .where(
                AiRunEvent.run_id == event.run_id,
            )
            .order_by(AiRunEvent.seq.desc())
            .limit(1)
        )

        expected_seq = previous_seq + 1 if previous_seq is not None else 1

        if event.seq != expected_seq:
            raise ResearchDataIntegrityError("Research event sequence gap")

        row = AiRunEvent(
            run_id=event.run_id,
            seq=event.seq,
            type=event.event_type.value,
            payload=json.loads(
                event.payload_json,
            ),
            created_at=event.created_at,
        )

        self._session.add(row)

        await self._session.flush()

    async def list_after(
        self,
        *,
        run_id: UUID,
        identity: ResearchIdentity,
        after_seq: int,
        limit: int = 100,
    ) -> tuple[ResearchEvent, ...]:
        """Возвращает страницу событий после cursor."""
        self._require_transaction()

        if type(after_seq) is not int or not 0 <= after_seq <= 2**63 - 1:
            raise ValueError("Invalid event cursor")

        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid event page size")

        statement = (
            select(AiRunEvent)
            .join(
                AiResearchRun,
                AiResearchRun.run_id == AiRunEvent.run_id,
            )
            .where(
                AiRunEvent.run_id == run_id,
                AiRunEvent.seq > after_seq,
                AiResearchRun.tenant_id == identity.tenant_id,
                AiResearchRun.user_id == identity.user_id,
            )
            .order_by(AiRunEvent.seq.asc())
            .limit(limit)
        )

        result = await self._session.execute(
            statement,
        )

        rows = result.scalars().all()

        try:
            return tuple(
                ResearchEvent(
                    run_id=row.run_id,
                    seq=row.seq,
                    event_type=ResearchEventType(
                        row.type,
                    ),
                    payload_json=json.dumps(
                        row.payload,
                        ensure_ascii=False,
                        allow_nan=False,
                    ),
                    created_at=row.created_at,
                )
                for row in rows
            )

        except (ValueError, TypeError) as exc:
            raise ResearchDataIntegrityError(
                "Invalid persisted research event"
            ) from exc
