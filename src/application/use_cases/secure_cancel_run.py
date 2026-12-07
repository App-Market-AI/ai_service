from src.application.ports.cancellation_repository import (
    CancellationRepositoryPort,
)
from src.application.schemas.research_request import CancelRunDTO
from src.application.schemas.research_response import CancelRunResponseDTO
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.policy import SecurityPolicy


class SecureCancelRunService:
    """Выполняет отмену исследования с подтверждённой identity."""

    def __init__(
        self,
        repository: CancellationRepositoryPort,
    ) -> None:
        self._repository = repository

    async def execute(
        self,
        request: CancelRunDTO,
        *,
        security_context: SecurityContext | None,
    ) -> CancelRunResponseDTO:
        """Проверяет разрешения и регистрирует запрос отмены."""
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

        return await self._repository.request_cancel(
            request,
            security_context=context,
        )
