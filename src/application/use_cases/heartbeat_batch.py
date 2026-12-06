from src.application.ports.heartbeat_repository import (
    HeartbeatRepositoryPort,
)
from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatBatchResponseDTO,
)
from src.domain.security import (
    SecurityContext,
    SecurityPermission,
    SecurityPolicy,
)


class HeartbeatBatchService:
    """Управляет пакетным продлением Worker Lease."""

    def __init__(
        self,
        repository: HeartbeatRepositoryPort,
    ) -> None:
        self._repository = repository

    async def execute(
        self,
        request: HeartbeatBatchDTO,
        *,
        security_context: SecurityContext | None = None,
    ) -> HeartbeatBatchResponseDTO:
        """Продлевает Lease аутентифицированного Worker."""
        context = SecurityPolicy.require_context(
            security_context,
        )

        SecurityPolicy.ensure_permission(
            context,
            SecurityPermission.HEARTBEAT,
        )

        SecurityPolicy.ensure_worker_identity(
            context,
            request.worker_id,
        )

        return await self._repository.heartbeat_batch(
            request=request,
        )
