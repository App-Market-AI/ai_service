from unittest.mock import AsyncMock, Mock

import pytest

from src.application.use_cases.complete_research import (
    CompleteResearchUseCase,
)
from src.application.use_cases.fail_research import (
    FailResearchUseCase,
)
from src.core import finalization_runtime
from src.core.finalization_runtime import (
    FinalizationRuntime,
    finalization_runtime_lifespan,
)
from src.core.finalization_services import (
    create_finalization_services,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


@pytest.fixture
def config():
    """Создаёт настройки подсистемы финализации."""
    return Mock(
        POSTGRES_FINALIZATION_ENABLED=True,
        SERVICE_AUTH_ENABLED=True,
        GRPC_TLS_ENABLED=True,
        POSTGRES_STATEMENT_TIMEOUT_MS=2000,
        POSTGRES_LOCK_TIMEOUT_MS=500,
        POSTGRES_FINALIZATION_RECEIPT_RETENTION_SECONDS=86400,
        POSTGRES_FINALIZATION_RESULT_RETENTION_DAYS=30,
    )


@pytest.fixture
def postgres():
    """Создаёт тестовый PostgreSQL Finalization Pool."""
    return Mock(
        role=PostgresRuntimeRole.FINALIZATION,
        initialized=True,
        session_factory=Mock(),
        start=AsyncMock(),
        stop=AsyncMock(),
        is_healthy=AsyncMock(return_value=True),
    )


@pytest.fixture
def pool_factory(monkeypatch, postgres):
    """Подменяет создание PostgreSQL Runtime Pool."""
    factory = Mock(return_value=postgres)

    monkeypatch.setattr(
        finalization_runtime,
        "build_postgres_runtime_pool",
        factory,
    )

    return factory


def test_finalization_role_has_no_group():
    """Подтверждает использование прямой PostgreSQL-роли."""
    with pytest.raises(ValueError):
        _ = PostgresRuntimeRole.FINALIZATION.group_name


def test_create_finalization_services(config, postgres):
    """Создаёт оба прикладных сценария финализации."""
    services = create_finalization_services(
        postgres,
        config,
    )

    assert isinstance(
        services.complete_research,
        CompleteResearchUseCase,
    )

    assert isinstance(
        services.fail_research,
        FailResearchUseCase,
    )


@pytest.mark.parametrize(
    "role",
    [
        PostgresRuntimeRole.API,
        PostgresRuntimeRole.CLAIM,
        PostgresRuntimeRole.EXECUTION,
        PostgresRuntimeRole.MAINTENANCE,
    ],
)
def test_finalization_rejects_foreign_pool(
    config,
    postgres,
    role,
):
    """Запрещает использование чужого PostgreSQL Pool."""
    postgres.role = role

    with pytest.raises(
        ValueError,
        match="ai_finalization",
    ):
        create_finalization_services(
            postgres,
            config,
        )


def test_finalization_rejects_uninitialized_pool(
    config,
    postgres,
):
    """Запрещает создание сценариев до запуска пула."""
    postgres.initialized = False

    with pytest.raises(
        RuntimeError,
        match="not initialized",
    ):
        create_finalization_services(
            postgres,
            config,
        )


@pytest.mark.asyncio
async def test_finalization_runtime_lifecycle(
    config,
    postgres,
    pool_factory,
):
    """Запускает и корректно закрывает Finalization Runtime."""
    async with finalization_runtime_lifespan(
        config,
    ) as runtime:
        assert isinstance(
            runtime,
            FinalizationRuntime,
        )

        assert runtime.postgres is postgres

        assert isinstance(
            runtime.complete_research,
            CompleteResearchUseCase,
        )

        assert isinstance(
            runtime.fail_research,
            FailResearchUseCase,
        )

        postgres.start.assert_awaited_once()

        postgres.stop.assert_not_awaited()

        pool_factory.assert_called_once_with(
            config,
            role=PostgresRuntimeRole.FINALIZATION,
        )

    postgres.stop.assert_awaited_once()


@pytest.mark.asyncio
async def test_finalization_runtime_cleans_up_startup_failure(
    config,
    postgres,
    pool_factory,
):
    """Освобождает ресурсы при ошибке запуска."""
    postgres.start.side_effect = RuntimeError(
        "Database security verification failed",
    )

    with pytest.raises(
        RuntimeError,
        match="security verification failed",
    ):
        async with finalization_runtime_lifespan(config):
            pytest.fail("Runtime must not start")

    postgres.stop.assert_awaited_once()


@pytest.mark.asyncio
async def test_finalization_runtime_cleans_up_application_failure(
    config,
    postgres,
    pool_factory,
):
    """Освобождает ресурсы при исключении внутри lifespan."""
    with pytest.raises(
        RuntimeError,
        match="Application failed",
    ):
        async with finalization_runtime_lifespan(config):
            raise RuntimeError(
                "Application failed",
            )

    postgres.stop.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "healthy",
    [
        True,
        False,
    ],
)
async def test_finalization_runtime_health(
    config,
    postgres,
    pool_factory,
    healthy,
):
    """Возвращает состояние защищённого PostgreSQL Pool."""
    postgres.is_healthy.return_value = healthy

    async with finalization_runtime_lifespan(
        config,
    ) as runtime:
        assert await runtime.is_healthy() is healthy

    postgres.is_healthy.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "message"),
    [
        (
            "POSTGRES_FINALIZATION_ENABLED",
            "Finalization Runtime is disabled",
        ),
        (
            "SERVICE_AUTH_ENABLED",
            "Finalization requires service authentication",
        ),
        (
            "GRPC_TLS_ENABLED",
            "Finalization requires gRPC TLS",
        ),
    ],
)
async def test_runtime_rejects_unsafe_configuration(
    config,
    pool_factory,
    field,
    message,
):
    """Не создаёт пул при небезопасной конфигурации."""
    setattr(
        config,
        field,
        False,
    )

    with pytest.raises(
        ValueError,
        match=message,
    ):
        async with finalization_runtime_lifespan(config):
            pytest.fail("Runtime must not start")

    pool_factory.assert_not_called()
