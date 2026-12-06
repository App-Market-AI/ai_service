from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
    ClaimResearchResponseDTO,
)
from src.application.use_cases.claim_research import (
    ClaimResearchService,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity


def build_worker_context(
    worker_id: str = "worker-01",
) -> SecurityContext:
    """Создаёт подтверждённую identity Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject=worker_id,
        ),
        worker_id=worker_id,
    )


def build_request(
    *,
    worker_id: str = "worker-01",
    wait_ms: int = 0,
) -> ClaimResearchDTO:
    """Создаёт тестовый запрос Claim."""
    return ClaimResearchDTO(
        worker_id=worker_id,
        claim_request_id=uuid4(),
        max_n=10,
        wait_ms=wait_ms,
    )


@pytest.mark.asyncio
async def test_claim_requires_authentication():
    """Запрещает Claim без подтверждённого контекста."""
    repository = AsyncMock()

    service = ClaimResearchService(repository)

    with pytest.raises(UnauthenticatedError):
        await service.execute(
            build_request(),
            security_context=None,
        )

    repository.claim_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_claim_rejects_worker_identity_mismatch():
    """Запрещает подмену Worker identity."""
    repository = AsyncMock()

    service = ClaimResearchService(repository)

    with pytest.raises(SecurityIdentityMismatchError):
        await service.execute(
            build_request(worker_id="worker-02"),
            security_context=build_worker_context(),
        )

    repository.claim_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_immediate_claim_finalizes_empty_response():
    """Сохраняет пустой результат немедленного Claim."""
    repository = AsyncMock()

    repository.claim_batch.return_value = ClaimResearchResponseDTO(
        assignments=(),
    )

    service = ClaimResearchService(repository)

    result = await service.execute(
        build_request(wait_ms=0),
        security_context=build_worker_context(),
    )

    assert result.no_work

    assert repository.claim_batch.await_count == 1

    assert repository.claim_batch.await_args.kwargs["finalize_empty"] is True


@pytest.mark.asyncio
async def test_long_poll_does_not_finalize_empty_early():
    """Не завершает команду при промежуточном отсутствии работы."""
    repository = AsyncMock()

    async def claim_batch(**kwargs):
        return ClaimResearchResponseDTO(
            assignments=(),
            finalized=kwargs["finalize_empty"],
        )

    repository.claim_batch.side_effect = claim_batch

    service = ClaimResearchService(
        repository,
        poll_interval_seconds=0.005,
    )

    result = await service.execute(
        build_request(wait_ms=20),
        security_context=build_worker_context(),
    )

    assert result.no_work
    assert result.finalized

    calls = repository.claim_batch.await_args_list

    assert len(calls) >= 2

    assert all(not call.kwargs["finalize_empty"] for call in calls[:-1])

    assert calls[-1].kwargs["finalize_empty"]

    assert len({call.kwargs["request_hash"] for call in calls}) == 1


@pytest.mark.asyncio
async def test_claim_replayed_empty_response_returns_immediately():
    """Не повторяет ожидание завершённого пустого Claim."""
    repository = AsyncMock()

    repository.claim_batch.return_value = ClaimResearchResponseDTO(
        assignments=(),
        finalized=True,
    )

    service = ClaimResearchService(repository)

    result = await service.execute(
        build_request(wait_ms=10_000),
        security_context=build_worker_context(),
    )

    assert result.no_work
    assert result.finalized

    repository.claim_batch.assert_awaited_once()
