from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)

from src.application.schemas.research_request import CancelRunDTO
from src.application.schemas.research_response import CancelRunResponseDTO
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import ResearchNotFoundError
from src.domain.research.events import ResearchEventType
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.policy import SecurityPolicy
from src.infrastructure.postgres.models.ai_research_run import (
    AiResearchRun,
)
from src.infrastructure.postgres.models.ai_run_event import (
    AiRunEvent,
)
from src.infrastructure.postgres.security_context import (
    DatabaseSecurityContext,
    PostgresSecurityContextBinder,
)


class TransactionalCancellationAdapter:
    """Атомарно регистрирует запрос отмены исследования."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def request_cancel(
        self,
        request: CancelRunDTO,
        *,
        security_context: SecurityContext,
    ) -> CancelRunResponseDTO:
        """Регистрирует отмену в защищённой транзакции."""
        SecurityPolicy.ensure_permission(
            security_context,
            SecurityPermission.CANCEL_RESEARCH,
        )

        identity = SecurityPolicy.ensure_research_identity(
            security_context,
            request.identity,
        )

        async with (
            self._session_factory() as session,
            session.begin(),
        ):
            await PostgresSecurityContextBinder.bind(
                session,
                DatabaseSecurityContext(
                    identity=identity,
                ),
            )

            statement = (
                select(
                    AiResearchRun.status,
                    AiResearchRun.cancel_requested,
                    AiResearchRun.event_seq,
                )
                .where(
                    AiResearchRun.run_id == request.run_id,
                    AiResearchRun.tenant_id == identity.tenant_id,
                    AiResearchRun.user_id == identity.user_id,
                )
                .with_for_update(
                    of=AiResearchRun,
                )
            )

            result = await session.execute(statement)

            run = result.mappings().one_or_none()

            if run is None:
                raise ResearchNotFoundError(
                    "Research was not found",
                )

            status = ResearchStatus(run["status"])

            # Терминальные исследования не изменяем.
            if status.is_terminal:
                return CancelRunResponseDTO(
                    status=status,
                    cancel_requested=run["cancel_requested"],
                )

            # Повторная отмена не создаёт новое событие.
            if run["cancel_requested"]:
                return CancelRunResponseDTO(
                    status=status,
                    cancel_requested=True,
                )

            now = await session.scalar(
                select(func.clock_timestamp()),
            )

            if now is None:
                raise RuntimeError(
                    "Database time is unavailable",
                )

            update_statement = (
                update(AiResearchRun)
                .where(
                    AiResearchRun.run_id == request.run_id,
                    AiResearchRun.tenant_id == identity.tenant_id,
                    AiResearchRun.user_id == identity.user_id,
                    AiResearchRun.status == status,
                    AiResearchRun.cancel_requested.is_(False),
                )
                .values(
                    cancel_requested=True,
                    cancel_requested_at=now,
                    event_seq=AiResearchRun.event_seq + 1,
                )
                .returning(
                    AiResearchRun.event_seq,
                )
                .execution_options(
                    synchronize_session=False,
                )
            )

            event_seq = await session.scalar(
                update_statement,
            )

            if event_seq is None:
                raise RuntimeError(
                    "Cancellation state changed unexpectedly",
                )

            await session.execute(
                insert(AiRunEvent).values(
                    run_id=request.run_id,
                    seq=event_seq,
                    type=ResearchEventType.WARNING.value,
                    payload={
                        "code": "cancel_requested",
                        "status": status.value,
                    },
                    created_at=now,
                ),
            )

            return CancelRunResponseDTO(
                status=status,
                cancel_requested=True,
            )
