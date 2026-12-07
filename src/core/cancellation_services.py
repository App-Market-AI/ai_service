from src.application.use_cases.secure_cancel_run import (
    SecureCancelRunService,
)
from src.infrastructure.postgres.adapters.transactional_cancellation import (
    TransactionalCancellationAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


def create_secure_cancel_run_service(
    postgres: PostgresRuntimePool,
) -> SecureCancelRunService:
    """Создаёт защищённый сервис отмены исследований."""
    if postgres.role != PostgresRuntimeRole.API:
        raise ValueError(
            "Cancellation requires API PostgreSQL role",
        )

    repository = TransactionalCancellationAdapter(
        session_factory=postgres.session_factory,
    )

    return SecureCancelRunService(
        repository=repository,
    )
