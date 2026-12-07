from dataclasses import dataclass

from src.application.use_cases.complete_research import (
    CompleteResearchUseCase,
)
from src.application.use_cases.fail_research import (
    FailResearchUseCase,
)
from src.core.config import AppSettings
from src.infrastructure.postgres.adapters.transactional_finalization import (
    TransactionalFinalizationAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


@dataclass(frozen=True, slots=True)
class FinalizationServices:
    """Содержит прикладные сценарии финализации."""

    complete_research: CompleteResearchUseCase

    fail_research: FailResearchUseCase


def create_finalization_services(
    postgres: PostgresRuntimePool,
    config: AppSettings,
) -> FinalizationServices:
    """Создаёт сценарии финализации через защищённый PostgreSQL Pool."""
    if not config.POSTGRES_FINALIZATION_ENABLED:
        raise ValueError(
            "Finalization Runtime is disabled",
        )

    if postgres.role != PostgresRuntimeRole.FINALIZATION:
        raise ValueError(
            "Finalization requires ai_finalization database role",
        )

    if not postgres.initialized:
        raise RuntimeError(
            "Finalization PostgreSQL Pool is not initialized",
        )

    repository = TransactionalFinalizationAdapter(
        session_factory=postgres.session_factory,
        statement_timeout_ms=(config.POSTGRES_STATEMENT_TIMEOUT_MS),
        lock_timeout_ms=(config.POSTGRES_LOCK_TIMEOUT_MS),
        receipt_retention_seconds=(
            config.POSTGRES_FINALIZATION_RECEIPT_RETENTION_SECONDS
        ),
        result_retention_days=(config.POSTGRES_FINALIZATION_RESULT_RETENTION_DAYS),
    )

    return FinalizationServices(
        complete_research=CompleteResearchUseCase(
            repository=repository,
        ),
        fail_research=FailResearchUseCase(
            repository=repository,
        ),
    )
