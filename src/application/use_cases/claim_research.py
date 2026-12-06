import asyncio

from src.application.ports.claim_repository import (
    ClaimRepositoryPort,
)
from src.application.schemas.claim_research import (
    ClaimResearchDTO,
    ClaimResearchResponseDTO,
)
from src.application.services.claim_request_hash import (
    calculate_claim_request_hash,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.policy import SecurityPolicy


class ClaimResearchService:
    """Управляет получением исследований Worker."""

    def __init__(
        self,
        repository: ClaimRepositoryPort,
        *,
        poll_interval_seconds: float = 0.5,
        transaction_timeout_seconds: float = 5.0,
    ) -> None:
        if poll_interval_seconds <= 0:
            raise ValueError("Invalid poll interval")

        if transaction_timeout_seconds <= 0:
            raise ValueError("Invalid transaction timeout")

        self._repository = repository

        self._poll_interval_seconds = poll_interval_seconds

        self._transaction_timeout_seconds = transaction_timeout_seconds

    async def execute(
        self,
        request: ClaimResearchDTO,
        *,
        security_context: SecurityContext | None,
    ) -> ClaimResearchResponseDTO:
        """Возвращает назначения подтверждённого Worker."""
        context = SecurityPolicy.require_context(
            security_context,
        )

        SecurityPolicy.ensure_permission(
            context,
            SecurityPermission.CLAIM_RESEARCH,
        )

        SecurityPolicy.ensure_worker_identity(
            context,
            request.worker_id,
        )

        request_hash = calculate_claim_request_hash(
            request,
        )

        loop = asyncio.get_running_loop()

        deadline = loop.time() + request.wait_ms / 1000

        while True:
            remaining = deadline - loop.time()

            finalize_empty = remaining <= 0

            async with asyncio.timeout(
                self._transaction_timeout_seconds,
            ):
                response = await self._repository.claim_batch(
                    request=request,
                    request_hash=request_hash,
                    finalize_empty=finalize_empty,
                )

            if response.finalized:
                return response

            remaining = deadline - loop.time()

            if remaining <= 0:
                continue

            # Во время ожидания транзакция
            # и PostgreSQL Connection уже закрыты.
            await asyncio.sleep(
                min(
                    self._poll_interval_seconds,
                    remaining,
                ),
            )
