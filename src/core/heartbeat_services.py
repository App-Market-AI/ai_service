from src.application.use_cases.heartbeat_batch import (
    HeartbeatBatchService,
)
from src.core.config import AppSettings
from src.domain.research.heartbeat import (
    HeartbeatPolicy,
)
from src.infrastructure.postgres.adapters.transactional_heartbeat import (
    TransactionalHeartbeatAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


def create_heartbeat_batch_service(
    postgres: PostgresRuntimePool,
    config: AppSettings,
) -> HeartbeatBatchService:
    """Создаёт сервис продления Worker Lease."""
    if postgres.role != PostgresRuntimeRole.EXECUTION:
        raise ValueError(
            "Heartbeat requires execution runtime pool",
        )

    repository = TransactionalHeartbeatAdapter(
        session_factory=postgres.session_factory,
        policy=HeartbeatPolicy(
            lease_seconds=60,
        ),
        statement_timeout_ms=(config.POSTGRES_STATEMENT_TIMEOUT_MS),
        lock_timeout_ms=(config.POSTGRES_LOCK_TIMEOUT_MS),
    )

    return HeartbeatBatchService(
        repository=repository,
    )
