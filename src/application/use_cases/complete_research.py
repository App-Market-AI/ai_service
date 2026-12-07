from src.application.ports.finalization_repository import (
    FinalizationRepositoryPort,
)
from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    ResearchFinalizationResultDTO,
)


class CompleteResearchUseCase:
    """Выполняет успешное завершение исследования."""

    def __init__(
        self,
        repository: FinalizationRepositoryPort,
    ) -> None:
        """Инициализирует сценарий успешной финализации."""
        self._repository = repository

    async def execute(
        self,
        *,
        request: CompleteResearchDTO,
    ) -> ResearchFinalizationResultDTO:
        """Атомарно завершает исследование с результатом."""
        return await self._repository.complete(
            request=request,
        )
