from typing import Protocol

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatBatchResponseDTO,
)


class HeartbeatRepositoryPort(Protocol):
    """Определяет контракт продления Worker Lease."""

    async def heartbeat_batch(
        self,
        *,
        request: HeartbeatBatchDTO,
    ) -> HeartbeatBatchResponseDTO:
        """Продлевает действующие Lease указанного Worker."""
        ...
