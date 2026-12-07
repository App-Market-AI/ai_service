import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from src.core import settings
from src.core.cancellation_services import (
    create_secure_cancel_run_service,
)
from src.core.claim_runtime import (
    ClaimRuntime,
    claim_runtime_lifespan,
)
from src.core.config import AppSettings
from src.core.execution_runtime import (
    ExecutionRuntime,
    execution_runtime_lifespan,
)
from src.core.finalization_runtime import (
    FinalizationRuntime,
    finalization_runtime_lifespan,
)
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
from src.presentation.grpc.servicers import (
    AIExecutionServicer,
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


def _validate_api_configuration(
    config: AppSettings,
) -> None:
    """Проверяет согласованность конфигурации AI API."""
    if config.APP_ROLE != ProcessRole.API:
        raise ValueError(
            "API lifespan requires APP_ROLE=api",
        )

    # Проверяем конфигурацию внутреннего Execution API.
    if config.POSTGRES_EXECUTION_ENABLED:
        if not config.POSTGRES_RUNTIME_ENABLED:
            raise ValueError(
                "Execution API requires PostgreSQL runtime",
            )

        if not config.POSTGRES_CLAIM_ENABLED:
            raise ValueError(
                "Execution API requires PostgreSQL Claim",
            )

        if not config.SERVICE_AUTH_ENABLED:
            raise ValueError(
                "Execution API requires service authentication",
            )

        if not config.GRPC_TLS_ENABLED:
            raise ValueError(
                "Execution API requires gRPC TLS",
            )

    # Проверяем конфигурацию Transactional Finalization.
    if config.POSTGRES_FINALIZATION_ENABLED:
        if not config.POSTGRES_RUNTIME_ENABLED:
            raise ValueError(
                "Finalization API requires PostgreSQL runtime",
            )

        if not config.POSTGRES_EXECUTION_ENABLED:
            raise ValueError(
                "Finalization API requires Execution Runtime",
            )

        if not config.POSTGRES_CLAIM_ENABLED:
            raise ValueError(
                "Finalization API requires PostgreSQL Claim",
            )

        if not config.SERVICE_AUTH_ENABLED:
            raise ValueError(
                "Finalization API requires service authentication",
            )

        if not config.GRPC_TLS_ENABLED:
            raise ValueError(
                "Finalization API requires gRPC TLS",
            )

    # Проверяем конфигурацию Durable Admission.
    if config.POSTGRES_DURABLE_ADMISSION_ENABLED:
        if not config.POSTGRES_RUNTIME_ENABLED:
            raise ValueError(
                "Durable admission requires PostgreSQL runtime",
            )

        if not config.SERVICE_AUTH_ENABLED:
            raise ValueError(
                "Durable admission requires service authentication",
            )

        if not config.GRPC_TLS_ENABLED:
            raise ValueError(
                "Durable admission requires gRPC TLS",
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
                    raise ValueError(
                        "Unsupported runtime database process",
                    )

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

    _validate_api_configuration(config)

    async with (
        infrastructure_lifespan(
            config=config,
        ) as resources,
        AsyncExitStack() as stack,
    ):
        claim_runtime: ClaimRuntime | None = None

        execution_runtime: ExecutionRuntime | None = None

        finalization_runtime: FinalizationRuntime | None = None

        execution_service: AIExecutionServicer | None = None

        secure_start_research = None

        secure_cancel_run = None

        # Инициализация Durable Admission.
        if config.POSTGRES_DURABLE_ADMISSION_ENABLED:
            if not isinstance(
                resources.postgres,
                PostgresRuntimePool,
            ):
                raise ValueError(
                    "Durable admission requires runtime PostgreSQL pool",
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

        # Инициализация защищённого Cancellation API.
        if config.POSTGRES_CANCELLATION_ENABLED:
            if not isinstance(
                resources.postgres,
                PostgresRuntimePool,
            ):
                raise ValueError(
                    "Cancellation requires runtime PostgreSQL pool",
                )

            if not config.SERVICE_AUTH_ENABLED:
                raise ValueError(
                    "Cancellation requires service authentication",
                )

            if not config.GRPC_TLS_ENABLED:
                raise ValueError(
                    "Cancellation requires gRPC TLS",
                )

            secure_cancel_run = create_secure_cancel_run_service(
                resources.postgres,
            )

        # Инициализация внутреннего Execution API.
        if config.POSTGRES_EXECUTION_ENABLED:
            claim_runtime = await stack.enter_async_context(
                claim_runtime_lifespan(config),
            )

            execution_runtime = await stack.enter_async_context(
                execution_runtime_lifespan(config),
            )

            # Инициализация отдельного Finalization Runtime.
            if config.POSTGRES_FINALIZATION_ENABLED:
                finalization_runtime = await stack.enter_async_context(
                    finalization_runtime_lifespan(config),
                )

            # Создаём Execution Servicer после запуска всех ресурсов.
            execution_service = AIExecutionServicer(
                claim_research=claim_runtime.service,
                heartbeat_batch=execution_runtime.heartbeat_service,
                complete_research=(
                    finalization_runtime.complete_research
                    if finalization_runtime is not None
                    else None
                ),
                fail_research=(
                    finalization_runtime.fail_research
                    if finalization_runtime is not None
                    else None
                ),
            )

        async def readiness_probe() -> bool:
            """Проверяет доступность обязательных зависимостей."""
            dependency_health = await resources.health()

            if not dependency_health.ready:
                return False

            # Проверяем наличие обязательных Execution Runtime.
            if config.POSTGRES_EXECUTION_ENABLED and (
                claim_runtime is None or execution_runtime is None
            ):
                return False

            # Проверяем наличие обязательного Finalization Runtime.
            if config.POSTGRES_FINALIZATION_ENABLED and finalization_runtime is None:
                return False

            runtime_pools: list[PostgresRuntimePool] = []

            if claim_runtime is not None:
                runtime_pools.append(
                    claim_runtime.postgres,
                )

            if execution_runtime is not None:
                runtime_pools.append(
                    execution_runtime.postgres,
                )

            if finalization_runtime is not None:
                runtime_pools.append(
                    finalization_runtime.postgres,
                )

            if not runtime_pools:
                return True

            # Параллельно проверяем состояние всех активных пулов.
            runtime_health = await asyncio.gather(
                *(postgres.is_healthy() for postgres in runtime_pools),
                return_exceptions=True,
            )

            return all(healthy is True for healthy in runtime_health)

        # Инициализация публичного AI API.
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
            secure_cancel_run=secure_cancel_run,
        )

        # Инициализация gRPC Server.
        grpc_server = GrpcServer(
            ai_service,
            config=config,
            readiness_probe=readiness_probe,
            execution_service=execution_service,
        )

        # Регистрируем остановку сервера после регистрации
        # всех Runtime, чтобы сервер завершался первым.
        stack.push_async_callback(
            grpc_server.stop,
        )

        await grpc_server.start()

        yield grpc_server
