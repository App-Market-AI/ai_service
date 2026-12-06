from src.application.use_cases.secure_start_research import (
    SecureStartResearchService,
)
from src.application.use_cases.start_research import (
    StartResearchConfig,
    StartResearchService,
)
from src.core.config import AppSettings
from src.core.research_policy import create_limits_policy
from src.domain.research.capacity import CapacityLimits
from src.infrastructure.postgres.application_unit_of_work import (
    ApplicationPostgresUnitOfWorkFactory,
)
from src.infrastructure.postgres.client import PostgresClient
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from src.infrastructure.postgres.secure_unit_of_work import (
    SecureApplicationPostgresUnitOfWorkFactory,
)


def create_start_research_service(
    postgres: PostgresClient,
    config: AppSettings,
    *,
    tenant_limits: CapacityLimits,
    tenant_weight: int = 1,
    graph_version: str = "1",
    state_schema_version: int = 1,
    model_policy_version: str = "1",
) -> StartResearchService:
    """Создаёт зависимости прикладного StartResearch."""
    uow_factory = ApplicationPostgresUnitOfWorkFactory(
        postgres.session_factory,
        statement_timeout_ms=(config.POSTGRES_STATEMENT_TIMEOUT_MS),
        lock_timeout_ms=(config.POSTGRES_LOCK_TIMEOUT_MS),
        retention_days=30,
    )

    return StartResearchService(
        unit_of_work_factory=uow_factory,
        limits_policy=create_limits_policy(config),
        config=StartResearchConfig(
            tenant_limits=tenant_limits,
            tenant_weight=tenant_weight,
            graph_version=graph_version,
            state_schema_version=state_schema_version,
            model_policy_version=model_policy_version,
        ),
    )


def create_secure_start_research_service(
    postgres: PostgresRuntimePool,
    config: AppSettings,
    *,
    tenant_limits: CapacityLimits,
    tenant_weight: int = 1,
    graph_version: str = "1",
    state_schema_version: int = 1,
    model_policy_version: str = "1",
) -> SecureStartResearchService:
    """Создаёт защищённый прикладной StartResearch."""
    if postgres.role != PostgresRuntimeRole.API:
        raise ValueError("StartResearch requires API database pool")

    uow_factory = SecureApplicationPostgresUnitOfWorkFactory(
        postgres.session_factory,
        statement_timeout_ms=config.POSTGRES_STATEMENT_TIMEOUT_MS,
        lock_timeout_ms=config.POSTGRES_LOCK_TIMEOUT_MS,
        retention_days=30,
    )

    return SecureStartResearchService(
        unit_of_work_factory=uow_factory,
        limits_policy=create_limits_policy(config),
        config=StartResearchConfig(
            tenant_limits=tenant_limits,
            tenant_weight=tenant_weight,
            graph_version=graph_version,
            state_schema_version=state_schema_version,
            model_policy_version=model_policy_version,
        ),
    )
