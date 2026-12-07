from unittest.mock import AsyncMock, patch

import pytest

from src.core import settings
from src.core.lifespan import infrastructure_lifespan, lifespan
from src.core.resources import DependencyHealth
from src.core.settings.enums import ProcessRole


@pytest.mark.asyncio
async def test_api_lifespan():
    """Проверяет запуск API без обязательного Redis."""
    config = settings.model_copy(
        update={
            "APP_ROLE": "api",
            "LLM_ENABLED": False,
        }
    )

    with (
        patch(
            "src.core.lifespan.PostgresClient",
        ) as postgres_class,
        patch(
            "src.core.lifespan.RedisClient",
        ) as redis_class,
    ):
        postgres = postgres_class.return_value

        postgres.connect = AsyncMock()
        postgres.disconnect = AsyncMock()

        async with infrastructure_lifespan(config) as resources:
            assert resources.postgres is postgres
            assert resources.redis is None
            assert not resources.redis_required

            postgres.connect.assert_awaited_once()

        postgres.disconnect.assert_awaited_once()

        redis_class.assert_not_called()


@pytest.mark.asyncio
async def test_postgres_startup_failure():
    """Проверяет очистку ресурсов при отказе PostgreSQL."""
    config = settings.model_copy(update={"APP_ROLE": "api"})

    with patch(
        "src.core.lifespan.PostgresClient",
    ) as postgres_class:
        postgres = postgres_class.return_value

        postgres.connect = AsyncMock(
            side_effect=OSError("connection failed"),
        )

        postgres.disconnect = AsyncMock()

        with pytest.raises(OSError):
            async with infrastructure_lifespan(config):
                pytest.fail("Lifespan must not start")

        postgres.disconnect.assert_awaited_once()


@pytest.mark.asyncio
async def test_shutdown_after_application_error():
    """Проверяет освобождение ресурсов после ошибки приложения."""
    config = settings.model_copy(update={"APP_ROLE": "api"})

    with patch(
        "src.core.lifespan.PostgresClient",
    ) as postgres_class:
        postgres = postgres_class.return_value

        postgres.connect = AsyncMock()
        postgres.disconnect = AsyncMock()

        with pytest.raises(RuntimeError):
            async with infrastructure_lifespan(config):
                raise RuntimeError("application failed")

        postgres.disconnect.assert_awaited_once()


@pytest.mark.asyncio
async def test_worker_optional_redis_failure():
    """Проверяет запуск Worker при недоступном Redis Cache."""
    config = settings.model_copy(
        update={
            "APP_ROLE": "worker",
            "LLM_ENABLED": False,
            "ANALYTICS_CLIENT_ENABLED": True,
            "ANALYTICS_CACHE_ENABLED": True,
        }
    )

    with (
        patch(
            "src.core.lifespan.PostgresClient",
        ) as postgres_class,
        patch(
            "src.core.lifespan.RedisClient",
        ) as redis_class,
    ):
        postgres = postgres_class.return_value

        postgres.connect = AsyncMock()
        postgres.disconnect = AsyncMock()

        redis = redis_class.return_value

        redis.connect = AsyncMock(side_effect=OSError("redis unavailable"))

        redis.disconnect = AsyncMock()

        async with infrastructure_lifespan(config) as resources:
            assert resources.postgres is postgres
            assert resources.redis is redis
            assert not resources.redis_required

        redis.disconnect.assert_awaited_once()
        postgres.disconnect.assert_awaited_once()


@pytest.mark.asyncio
async def test_paid_worker_requires_redis():
    """Проверяет запрет запуска платного Worker без Redis."""
    config = settings.model_copy(
        update={
            "APP_ROLE": "worker",
            "LLM_ENABLED": True,
        }
    )

    with (
        patch(
            "src.core.lifespan.PostgresClient",
        ) as postgres_class,
        patch(
            "src.core.lifespan.RedisClient",
        ) as redis_class,
    ):
        postgres = postgres_class.return_value

        postgres.connect = AsyncMock()
        postgres.disconnect = AsyncMock()

        redis = redis_class.return_value

        redis.connect = AsyncMock(side_effect=OSError("redis unavailable"))

        redis.disconnect = AsyncMock()

        with pytest.raises(OSError):
            async with infrastructure_lifespan(config):
                pytest.fail("Paid Worker must not start")

        redis.disconnect.assert_awaited_once()
        postgres.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    (
        "postgres_healthy",
        "redis_healthy",
        "redis_required",
        "expected",
    ),
    [
        (True, None, False, True),
        (False, None, False, False),
        (True, False, False, True),
        (True, False, True, False),
        (True, True, True, True),
        (False, True, True, False),
        (True, None, True, False),
    ],
)
def test_dependency_readiness(
    postgres_healthy,
    redis_healthy,
    redis_required,
    expected,
):
    """Проверяет политику доступности обязательных зависимостей."""
    health = DependencyHealth(
        postgres_healthy=postgres_healthy,
        redis_healthy=redis_healthy,
        redis_required=redis_required,
    )

    assert health.ready is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {"POSTGRES_RUNTIME_ENABLED": False},
            "Execution API requires PostgreSQL runtime",
        ),
        (
            {"POSTGRES_CLAIM_ENABLED": False},
            "Execution API requires PostgreSQL Claim",
        ),
        (
            {"SERVICE_AUTH_ENABLED": False},
            "Execution API requires service authentication",
        ),
        (
            {"GRPC_TLS_ENABLED": False},
            "Execution API requires gRPC TLS",
        ),
    ],
)
async def test_execution_api_security_requirements(
    overrides,
    message,
):
    """Проверяет обязательные требования безопасности Execution API."""
    config = settings.model_copy(
        update={
            "APP_ROLE": ProcessRole.API,
            "POSTGRES_EXECUTION_ENABLED": True,
            "POSTGRES_RUNTIME_ENABLED": True,
            "POSTGRES_CLAIM_ENABLED": True,
            "SERVICE_AUTH_ENABLED": True,
            "GRPC_TLS_ENABLED": True,
            **overrides,
        },
    )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        async with lifespan(config):
            pytest.fail("Execution API must not start")
