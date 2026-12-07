from typing import Protocol

from src.application.schemas.maintenance import (
    MaintenanceBatchResult,
)


class MaintenanceRepositoryPort(Protocol):
    """Определяет контракт фонового обслуживания исследований."""

    async def sweep(
        self,
        *,
        batch_size: int,
    ) -> MaintenanceBatchResult:
        """Обрабатывает ограниченную группу исследований."""
        ...
