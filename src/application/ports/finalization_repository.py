from typing import Protocol

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationResultDTO,
)


class FinalizationRepositoryPort(Protocol):
    """Определяет контракт транзакционной финализации исследований."""

    async def complete(
        self,
        *,
        request: CompleteResearchDTO,
    ) -> ResearchFinalizationResultDTO:
        """Атомарно сохраняет результат исследования."""
        ...

    async def fail(
        self,
        *,
        request: FailResearchDTO,
    ) -> ResearchFinalizationResultDTO:
        """Атомарно завершает исследование с ошибкой."""
        ...
