import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatBatchResponseDTO,
    HeartbeatItemDTO,
    HeartbeatResultDTO,
)
from src.application.use_cases.heartbeat_batch import (
    HeartbeatBatchService,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity


@pytest.fixture
def worker_context() -> SecurityContext:
    """Создаёт подтверждённую identity Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-01",
        ),
        worker_id="worker-01",
    )


def build_heartbeat_request() -> HeartbeatBatchDTO:
    """Создаёт команду продления Worker Lease."""
    return HeartbeatBatchDTO(
        worker_id="worker-01",
        items=(
            HeartbeatItemDTO(
                run_id=uuid4(),
                tenant_id=125,
                fence=1,
            ),
        ),
    )


@pytest.mark.asyncio
async def test_heartbeat_returns_repository_response(
    worker_context,
):
    """Возвращает результат авторизованного Heartbeat."""
    request = build_heartbeat_request()

    item = request.items[0]

    response = HeartbeatBatchResponseDTO(
        results=(
            HeartbeatResultDTO(
                run_id=item.run_id,
                tenant_id=item.tenant_id,
                fence=item.fence,
                status=LeaseHeartbeatStatus.LEASE_LOST,
            ),
        ),
    )

    repository = AsyncMock()

    repository.heartbeat_batch.return_value = response

    service = HeartbeatBatchService(
        repository=repository,
    )

    result = await service.execute(
        request,
        security_context=worker_context,
    )

    assert result == response

    repository.heartbeat_batch.assert_awaited_once_with(
        request=request,
    )


@pytest.mark.asyncio
async def test_heartbeat_requires_authentication():
    """Запрещает Heartbeat без аутентификации."""
    repository = AsyncMock()

    service = HeartbeatBatchService(repository)

    with pytest.raises(UnauthenticatedError):
        await service.execute(
            build_heartbeat_request(),
            security_context=None,
        )

    repository.heartbeat_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_heartbeat_rejects_worker_identity_mismatch(
    worker_context,
):
    """Запрещает подмену идентификатора Worker."""
    repository = AsyncMock()

    service = HeartbeatBatchService(repository)

    original = build_heartbeat_request()

    request = HeartbeatBatchDTO(
        worker_id="worker-02",
        items=original.items,
    )

    with pytest.raises(SecurityIdentityMismatchError):
        await service.execute(
            request,
            security_context=worker_context,
        )

    repository.heartbeat_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_backend_cannot_execute_heartbeat():
    """Запрещает Backend выполнять внутреннюю Worker-операцию."""
    repository = AsyncMock()

    service = HeartbeatBatchService(repository)

    context = SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
    )

    with pytest.raises(SecurityPermissionDeniedError):
        await service.execute(
            build_heartbeat_request(),
            security_context=context,
        )

    repository.heartbeat_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_heartbeat_propagates_repository_error(
    worker_context,
):
    """Не маскирует инфраструктурную ошибку Repository."""
    repository = AsyncMock()

    repository.heartbeat_batch.side_effect = RuntimeError(
        "PostgreSQL unavailable",
    )

    service = HeartbeatBatchService(repository)

    with pytest.raises(
        RuntimeError,
        match="PostgreSQL unavailable",
    ):
        await service.execute(
            build_heartbeat_request(),
            security_context=worker_context,
        )


@pytest.mark.asyncio
async def test_heartbeat_propagates_cancellation(
    worker_context,
):
    """Не подавляет отмену выполнения Heartbeat."""
    repository = AsyncMock()

    repository.heartbeat_batch.side_effect = asyncio.CancelledError()

    service = HeartbeatBatchService(repository)

    with pytest.raises(asyncio.CancelledError):
        await service.execute(
            build_heartbeat_request(),
            security_context=worker_context,
        )
