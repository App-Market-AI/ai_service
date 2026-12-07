from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from src.application.use_cases.heartbeat_batch import (
    HeartbeatBatchService,
)
from src.core.config import AppSettings
from src.core.heartbeat_services import (
    create_heartbeat_batch_service,
)
from src.core.postgres_runtime import (
    build_postgres_runtime_pool,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


@dataclass(frozen=True, slots=True)
class ExecutionRuntime:
    """Содержит ресурсы подсистемы Execution."""

    postgres: PostgresRuntimePool

    heartbeat_service: HeartbeatBatchService


@asynccontextmanager
async def execution_runtime_lifespan(
    config: AppSettings,
) -> AsyncIterator[ExecutionRuntime]:
    """Управляет жизненным циклом подсистемы Execution."""
    postgres = build_postgres_runtime_pool(
        config,
        role=PostgresRuntimeRole.EXECUTION,
    )

    try:
        await postgres.start()

        heartbeat_service = create_heartbeat_batch_service(
            postgres,
            config,
        )

        yield ExecutionRuntime(
            postgres=postgres,
            heartbeat_service=heartbeat_service,
        )

    finally:
        await postgres.stop()
