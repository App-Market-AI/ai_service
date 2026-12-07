from src.application.use_cases.sweep_research import (
    SweepResearchUseCase,
)
from src.core.config import AppSettings
from src.infrastructure.postgres.adapters.transactional_maintenance import (
    TransactionalMaintenanceAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from src.maintenance.runtime import MaintenanceRuntime


def create_maintenance_runtime(
    postgres: PostgresRuntimePool,
    config: AppSettings,
) -> MaintenanceRuntime:
    """Создаёт Runtime фонового обслуживания исследований."""
    if postgres.role != PostgresRuntimeRole.MAINTENANCE:
        raise ValueError(
            "Maintenance requires maintenance PostgreSQL role",
        )

    repository = TransactionalMaintenanceAdapter(
        session_factory=postgres.session_factory,
        max_attempts=config.WORKER_MAX_ATTEMPTS,
        retention_days=config.RESEARCH_RETENTION_DAYS,
    )

    use_case = SweepResearchUseCase(
        repository=repository,
    )

    return MaintenanceRuntime(
        use_case=use_case,
        batch_size=config.SWEEPER_BATCH_SIZE,
        polling_interval_seconds=config.SWEEPER_INTERVAL_SECONDS,
    )
