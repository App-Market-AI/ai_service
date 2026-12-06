from src.application.use_cases.claim_research import (
    ClaimResearchService,
)
from src.core.config import AppSettings
from src.domain.research.scheduling import (
    SchedulerPolicy,
)
from src.infrastructure.postgres.adapters.transactional_claim import (
    TransactionalClaimAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


def create_claim_research_service(
    postgres: PostgresRuntimePool,
    config: AppSettings,
) -> ClaimResearchService:
    """Создаёт сервис транзакционного назначения исследований."""
    if postgres.role != PostgresRuntimeRole.CLAIM:
        raise ValueError("Claim requires dedicated PostgreSQL role")

    repository = TransactionalClaimAdapter(
        session_factory=postgres.session_factory,
        scheduler_policy=SchedulerPolicy(
            max_attempts=3,
            aging_seconds=30,
        ),
        lease_seconds=60,
        statement_timeout_ms=(config.POSTGRES_STATEMENT_TIMEOUT_MS),
        lock_timeout_ms=(config.POSTGRES_LOCK_TIMEOUT_MS),
        receipt_retention_seconds=86_400,
    )

    return ClaimResearchService(
        repository=repository,
        poll_interval_seconds=0.5,
        transaction_timeout_seconds=5.0,
    )
