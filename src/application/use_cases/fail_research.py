from src.application.ports.finalization_repository import (
    FinalizationRepositoryPort,
)
from src.application.schemas.research_finalization import (
    FailResearchDTO,
    ResearchFinalizationResultDTO,
)


class FailResearchUseCase:
    """Выполняет завершение исследования с ошибкой."""

    def __init__(
        self,
        repository: FinalizationRepositoryPort,
    ) -> None:
        """Инициализирует сценарий финализации с ошибкой."""
        self._repository = repository

    async def execute(
        self,
        *,
        request: FailResearchDTO,
    ) -> ResearchFinalizationResultDTO:
        """Атомарно завершает исследование с ошибкой."""
        return await self._repository.fail(
            request=request,
        )
