from src.application.ports.maintenance_repository import (
    MaintenanceRepositoryPort,
)
from src.application.schemas.maintenance import (
    MaintenanceBatchResult,
)


class SweepResearchUseCase:
    """Запускает ограниченный проход обслуживания исследований."""

    def __init__(
        self,
        repository: MaintenanceRepositoryPort,
    ) -> None:
        self._repository = repository

    async def execute(
        self,
        *,
        batch_size: int,
    ) -> MaintenanceBatchResult:
        """Проверяет параметры и выполняет обработку batch."""
        if type(batch_size) is not int or not 1 <= batch_size <= 1000:
            raise ValueError(
                "Maintenance batch size must be between 1 and 1000",
            )

        return await self._repository.sweep(
            batch_size=batch_size,
        )
