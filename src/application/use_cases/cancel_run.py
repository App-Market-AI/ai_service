import json

from src.application.ports.unit_of_work import (
    SecureUnitOfWorkFactoryPort,
)
from src.application.schemas.research_request import (
    CancelRunDTO,
)
from src.application.schemas.research_response import (
    CancelRunResponseDTO,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import ResearchNotFoundError
from src.domain.research.events import (
    ResearchEvent,
    ResearchEventType,
)
from src.domain.research.policies import (
    ResearchLifecyclePolicy,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.policy import SecurityPolicy


class SecureCancelRunService:
    """Выполняет защищённый запрос отмены исследования."""

    def __init__(
        self,
        unit_of_work_factory: SecureUnitOfWorkFactoryPort,
    ) -> None:
        self._unit_of_work_factory = unit_of_work_factory

    async def execute(
        self,
        request: CancelRunDTO,
        *,
        security_context: SecurityContext | None,
    ) -> CancelRunResponseDTO:
        """Запрашивает отмену исследования его владельцем."""
        context = SecurityPolicy.require_context(
            security_context,
        )

        SecurityPolicy.ensure_permission(
            context,
            SecurityPermission.CANCEL_RESEARCH,
        )

        SecurityPolicy.ensure_research_identity(
            context,
            request.identity,
        )

        async with self._unit_of_work_factory(
            security_context=context,
        ) as uow:
            # Соблюдаем общий порядок блокировок Capacity → Run.
            await uow.capacity.lock_admission(
                tenant_id=request.identity.tenant_id,
            )

            previous = await uow.research.get_for_update(
                run_id=request.run_id,
                identity=request.identity,
            )

            if previous is None:
                raise ResearchNotFoundError(
                    "Research was not found",
                )

            now = await uow.research.database_now()

            updated = ResearchLifecyclePolicy.request_cancel(
                previous,
                now=now,
            )

            if updated == previous:
                return CancelRunResponseDTO(
                    status=previous.status,
                    cancel_requested=previous.cancel_requested,
                )

            # Немедленный терминальный переход требует отдельного
            # защищённого механизма изменения Capacity и Result.
            if updated.status.is_terminal:
                raise RuntimeError(
                    "Terminal cancellation adapter is required",
                )

            if updated.status != ResearchStatus.RUNNING:
                raise RuntimeError(
                    "Unexpected cancellation transition",
                )

            await uow.research.update(
                previous=previous,
                updated=updated,
            )

            await uow.events.append(
                ResearchEvent(
                    run_id=updated.run_id,
                    seq=updated.event_seq,
                    event_type=ResearchEventType.WARNING,
                    payload_json=json.dumps(
                        {
                            "code": "cancel_requested",
                            "status": updated.status.value,
                        },
                    ),
                    created_at=now,
                ),
            )

            await uow.commit()

            return CancelRunResponseDTO(
                status=updated.status,
                cancel_requested=updated.cancel_requested,
            )
