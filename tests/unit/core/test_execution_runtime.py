from unittest.mock import AsyncMock, patch

import pytest

from src.core import settings
from src.core.execution_runtime import (
    execution_runtime_lifespan,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


@pytest.mark.asyncio
async def test_execution_runtime_lifecycle():
    """Проверяет запуск и остановку Execution Runtime."""
    with (
        patch(
            "src.core.execution_runtime.build_postgres_runtime_pool",
        ) as pool_factory,
        patch(
            "src.core.execution_runtime.create_heartbeat_batch_service",
        ) as service_factory,
    ):
        postgres = pool_factory.return_value

        postgres.start = AsyncMock()
        postgres.stop = AsyncMock()

        async with execution_runtime_lifespan(
            settings,
        ) as runtime:
            assert runtime.postgres is postgres

            assert runtime.heartbeat_service is service_factory.return_value

            postgres.start.assert_awaited_once()

            postgres.stop.assert_not_awaited()

        pool_factory.assert_called_once_with(
            settings,
            role=PostgresRuntimeRole.EXECUTION,
        )

        service_factory.assert_called_once_with(
            postgres,
            settings,
        )

        postgres.stop.assert_awaited_once()


@pytest.mark.asyncio
async def test_execution_runtime_startup_failure():
    """Проверяет освобождение ресурсов при ошибке запуска."""
    with (
        patch(
            "src.core.execution_runtime.build_postgres_runtime_pool",
        ) as pool_factory,
        patch(
            "src.core.execution_runtime.create_heartbeat_batch_service",
        ) as service_factory,
    ):
        postgres = pool_factory.return_value

        postgres.start = AsyncMock(
            side_effect=OSError("connection failed"),
        )

        postgres.stop = AsyncMock()

        with pytest.raises(
            OSError,
            match="connection failed",
        ):
            async with execution_runtime_lifespan(settings):
                pytest.fail("Execution Runtime must not start")

        postgres.stop.assert_awaited_once()

        service_factory.assert_not_called()


@pytest.mark.asyncio
async def test_execution_runtime_application_failure():
    """Проверяет освобождение ресурсов при ошибке приложения."""
    with (
        patch(
            "src.core.execution_runtime.build_postgres_runtime_pool",
        ) as pool_factory,
        patch(
            "src.core.execution_runtime.create_heartbeat_batch_service",
        ),
    ):
        postgres = pool_factory.return_value

        postgres.start = AsyncMock()
        postgres.stop = AsyncMock()

        with pytest.raises(
            RuntimeError,
            match="application failed",
        ):
            async with execution_runtime_lifespan(settings):
                raise RuntimeError("application failed")

        postgres.stop.assert_awaited_once()
