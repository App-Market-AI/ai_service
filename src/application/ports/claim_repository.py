from typing import Protocol

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
    ClaimResearchResponseDTO,
)


class ClaimRepositoryPort(Protocol):
    """Определяет атомарное назначение исследований."""

    async def claim_batch(
        self,
        *,
        request: ClaimResearchDTO,
        request_hash: bytes,
        finalize_empty: bool,
    ) -> ClaimResearchResponseDTO:
        """Назначает исследования в одной транзакции.

        finalize_empty определяет необходимость сохранения
        пустого результата в durable command receipt.
        """
        ...
