from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from src.core import settings
from src.core.config import AppSettings
from src.core.postgres_runtime import (
    build_postgres_runtime_pool,
)
from src.core.research_policy import create_limits_policy
from src.core.research_services import (
    create_secure_start_research_service,
)
from src.core.resources import ApplicationResources
from src.core.settings.enums import ProcessRole
from src.domain.research.capacity import CapacityLimits
from src.infrastructure.postgres import PostgresClient
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from src.infrastructure.redis import RedisClient
from src.observability import get_logger
from src.presentation.grpc import AIService, GrpcServer
from src.presentation.grpc.mappers import (
    ResearchRequestMapper,
    ResearchResponseMapper,
)

logger = get_logger(__name__)


def _redis_required(
    config: AppSettings,
) -> bool:
    """Определяет обязательность Redis для процесса."""
    return config.APP_ROLE == ProcessRole.WORKER and config.LLM_ENABLED


def _redis_enabled(
    config: AppSettings,
) -> bool:
    """Определяет необходимость Redis для процесса."""
    if config.APP_ROLE != ProcessRole.WORKER:
        return False

    return config.LLM_ENABLED or (
        config.ANALYTICS_CLIENT_ENABLED and config.ANALYTICS_CACHE_ENABLED
    )


@asynccontextmanager
async def infrastructure_lifespan(
    config: AppSettings | None = None,
) -> AsyncIterator[ApplicationResources]:
    """Инициализирует ресурсы конкретной роли процесса."""
    config = config if config is not None else settings

    logger.info("infrastructure_starting")

    async with AsyncExitStack() as stack:
        postgres: PostgresClient | PostgresRuntimePool

        if config.POSTGRES_RUNTIME_ENABLED:
            match config.APP_ROLE:
                case ProcessRole.API:
                    runtime_role = PostgresRuntimeRole.API

                case ProcessRole.SWEEPER:
                    runtime_role = PostgresRuntimeRole.MAINTENANCE

                case _:
                    raise ValueError("Unsupported runtime database process")

            runtime_pool = build_postgres_runtime_pool(
                config,
                role=runtime_role,
            )

            stack.push_async_callback(
                runtime_pool.stop,
            )

            await runtime_pool.start()

            postgres = runtime_pool

        else:
            postgres = PostgresClient(
                config=config,
            )

            stack.push_async_callback(
                postgres.disconnect,
            )

            await postgres.connect()

        redis: RedisClient | None = None

        redis_required = _redis_required(config)

        if _redis_enabled(config):
            redis = RedisClient(
                config=config,
            )

            stack.push_async_callback(
                redis.disconnect,
            )

            try:
                await redis.connect()

            except Exception:
                if redis_required:
                    raise

                logger.warning(
                    "redis_optional_dependency_unavailable",
                    dependency="redis",
                    healthy=False,
                )

        resources = ApplicationResources(
            postgres=postgres,
            redis=redis,
            redis_required=redis_required,
        )

        logger.info("infrastructure_started")

        try:
            yield resources

        finally:
            logger.info("infrastructure_stopping")

    logger.info("infrastructure_stopped")


@asynccontextmanager
async def lifespan(
    config: AppSettings | None = None,
) -> AsyncIterator[GrpcServer]:
    """Управляет инфраструктурой и жизненным циклом AI API."""
    config = config if config is not None else settings

    if config.APP_ROLE != ProcessRole.API:
        raise ValueError("API lifespan requires APP_ROLE=api")

    async with infrastructure_lifespan(
        config=config,
    ) as resources:

        async def readiness_probe() -> bool:
            """Проверяет доступность обязательных зависимостей."""
            dependency_health = await resources.health()

            return dependency_health.ready

        async with AsyncExitStack() as stack:
            secure_start_research = None

            if config.POSTGRES_DURABLE_ADMISSION_ENABLED:
                if not config.SERVICE_AUTH_ENABLED:
                    raise ValueError(
                        "Durable admission requires service authentication"
                    )

                if not config.GRPC_TLS_ENABLED:
                    raise ValueError("Durable admission requires gRPC TLS")

                if not isinstance(
                    resources.postgres,
                    PostgresRuntimePool,
                ):
                    raise ValueError(
                        "Durable admission requires runtime PostgreSQL pool"
                    )

                secure_start_research = create_secure_start_research_service(
                    resources.postgres,
                    config,
                    tenant_limits=CapacityLimits(
                        max_active=5,
                        max_pending_admission=20,
                        max_outstanding=25,
                    ),
                )

            ai_service = AIService(
                request_mapper=ResearchRequestMapper(
                    max_query_length=config.RESEARCH_MAX_QUERY_LENGTH,
                ),
                response_mapper=ResearchResponseMapper(),
                limits_policy=create_limits_policy(config),
                start_research=None,
                secure_start_research=secure_start_research,
                get_run=None,
                cancel_run=None,
                watch_run=None,
            )

            grpc_server = GrpcServer(
                ai_service,
                config=config,
                readiness_probe=readiness_probe,
            )

            stack.push_async_callback(
                grpc_server.stop,
            )

            await grpc_server.start()

            yield grpc_server
