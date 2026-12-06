from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from src.application.use_cases.claim_research import (
    ClaimResearchService,
)
from src.core.claim_services import (
    create_claim_research_service,
)
from src.core.config import AppSettings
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
class ClaimRuntime:
    """Содержит ресурсы подсистемы Claim."""

    postgres: PostgresRuntimePool

    service: ClaimResearchService


@asynccontextmanager
async def claim_runtime_lifespan(
    config: AppSettings,
) -> AsyncIterator[ClaimRuntime]:
    """Управляет жизненным циклом подсистемы Claim."""
    postgres = build_postgres_runtime_pool(
        config,
        role=PostgresRuntimeRole.CLAIM,
    )

    try:
        await postgres.start()

        service = create_claim_research_service(
            postgres,
            config,
        )

        yield ClaimRuntime(
            postgres=postgres,
            service=service,
        )

    finally:
        await postgres.stop()
