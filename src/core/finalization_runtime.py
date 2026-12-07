from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from src.application.use_cases.complete_research import (
    CompleteResearchUseCase,
)
from src.application.use_cases.fail_research import (
    FailResearchUseCase,
)
from src.core.config import AppSettings
from src.core.finalization_services import (
    create_finalization_services,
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
class FinalizationRuntime:
    """Содержит ресурсы подсистемы финализации."""

    postgres: PostgresRuntimePool

    complete_research: CompleteResearchUseCase

    fail_research: FailResearchUseCase

    async def is_healthy(self) -> bool:
        """Проверяет доступность и безопасность PostgreSQL Pool."""
        return await self.postgres.is_healthy()


@asynccontextmanager
async def finalization_runtime_lifespan(
    config: AppSettings,
) -> AsyncIterator[FinalizationRuntime]:
    """Управляет жизненным циклом подсистемы финализации."""
    if not config.POSTGRES_FINALIZATION_ENABLED:
        raise ValueError(
            "Finalization Runtime is disabled",
        )

    if not config.SERVICE_AUTH_ENABLED:
        raise ValueError(
            "Finalization requires service authentication",
        )

    if not config.GRPC_TLS_ENABLED:
        raise ValueError(
            "Finalization requires gRPC TLS",
        )

    postgres = build_postgres_runtime_pool(
        config,
        role=PostgresRuntimeRole.FINALIZATION,
    )

    try:
        await postgres.start()

        services = create_finalization_services(
            postgres,
            config,
        )

        yield FinalizationRuntime(
            postgres=postgres,
            complete_research=services.complete_research,
            fail_research=services.fail_research,
        )

    finally:
        await postgres.stop()
