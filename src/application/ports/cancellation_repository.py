from typing import Protocol

from src.application.schemas.research_request import CancelRunDTO
from src.application.schemas.research_response import CancelRunResponseDTO
from src.domain.security.context import SecurityContext


class CancellationRepositoryPort(Protocol):
    """Определяет контракт защищённой отмены исследования."""

    async def request_cancel(
        self,
        request: CancelRunDTO,
        *,
        security_context: SecurityContext,
    ) -> CancelRunResponseDTO:
        """Атомарно регистрирует запрос отмены исследования."""
        ...
