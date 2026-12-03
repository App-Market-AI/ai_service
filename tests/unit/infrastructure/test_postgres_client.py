import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core import settings
from src.infrastructure.exceptions import (
    ResourceConnectionError,
    ResourceNotInitializedError,
)
from src.infrastructure.postgres import PostgresClient


@pytest.fixture
def postgres():
    """Создаёт клиент PostgreSQL для unit-тестов."""
    return PostgresClient(
        config=settings,
    )


@pytest.fixture
def mock_engine():
    """Создаёт тестовый SQLAlchemy Engine."""
    engine = MagicMock()

    engine.dispose = AsyncMock()

    return engine


def test_initial_state(postgres):
    """Проверяет исходное состояние клиента."""
    assert postgres.initialized is False


def test_engine_before_connection(postgres):
    """Проверяет запрет доступа к неинициализированному Engine."""
    with pytest.raises(ResourceNotInitializedError):
        _ = postgres.engine


def test_session_factory_before_connection(postgres):
    """Проверяет запрет получения фабрики до подключения."""
    with pytest.raises(ResourceNotInitializedError):
        _ = postgres.session_factory


@pytest.mark.asyncio
async def test_connect(postgres, mock_engine):
    """Проверяет успешную инициализацию PostgreSQL."""
    with (
        patch.object(
            postgres,
            "_create_engine",
            return_value=mock_engine,
        ),
        patch.object(
            postgres,
            "_ping_engine",
            new_callable=AsyncMock,
            return_value=True,
        ),
    ):
        await postgres.connect()

        assert postgres.initialized
        assert postgres.engine is mock_engine
        assert postgres.session_factory is not None

        await postgres.disconnect()

        mock_engine.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_connect_is_idempotent(postgres, mock_engine):
    """Проверяет повторное подключение."""
    with (
        patch.object(
            postgres,
            "_create_engine",
            return_value=mock_engine,
        ) as create_engine,
        patch.object(
            postgres,
            "_ping_engine",
            new_callable=AsyncMock,
            return_value=True,
        ),
    ):
        await postgres.connect()
        await postgres.connect()

        create_engine.assert_called_once()

        await postgres.disconnect()


@pytest.mark.asyncio
async def test_connection_failure_disposes_engine(
    postgres,
    mock_engine,
):
    """Проверяет освобождение Engine при ошибке подключения."""
    with (
        patch.object(
            postgres,
            "_create_engine",
            return_value=mock_engine,
        ),
        patch.object(
            postgres,
            "_ping_engine",
            new_callable=AsyncMock,
            side_effect=OSError("connection failed"),
        ),
    ):
        with pytest.raises(OSError):
            await postgres.connect()

        assert postgres.initialized is False

        mock_engine.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_failed_health_check(postgres, mock_engine):
    """Проверяет отклонение неуспешной проверки доступности."""
    with (
        patch.object(
            postgres,
            "_create_engine",
            return_value=mock_engine,
        ),
        patch.object(
            postgres,
            "_ping_engine",
            new_callable=AsyncMock,
            return_value=False,
        ),
    ):
        with pytest.raises(ResourceConnectionError):
            await postgres.connect()

        assert not postgres.initialized

        mock_engine.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_connect_cancellation_disposes_engine(
    postgres,
    mock_engine,
):
    """Проверяет очистку ресурсов при отмене подключения."""
    with (
        patch.object(
            postgres,
            "_create_engine",
            return_value=mock_engine,
        ),
        patch.object(
            postgres,
            "_ping_engine",
            new_callable=AsyncMock,
            side_effect=asyncio.CancelledError,
        ),
    ):
        with pytest.raises(asyncio.CancelledError):
            await postgres.connect()

        assert not postgres.initialized

        mock_engine.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_concurrent_connect(postgres, mock_engine):
    """Проверяет конкурентную инициализацию одного клиента."""
    with (
        patch.object(
            postgres,
            "_create_engine",
            return_value=mock_engine,
        ) as create_engine,
        patch.object(
            postgres,
            "_ping_engine",
            new_callable=AsyncMock,
            return_value=True,
        ),
    ):
        await asyncio.gather(
            postgres.connect(),
            postgres.connect(),
            postgres.connect(),
        )

        create_engine.assert_called_once()

        await postgres.disconnect()


@pytest.mark.asyncio
async def test_disconnect_without_connection(postgres):
    """Проверяет безопасную остановку неинициализированного клиента."""
    await postgres.disconnect()

    assert not postgres.initialized


@pytest.mark.asyncio
async def test_uninitialized_client_is_unhealthy(postgres):
    """Проверяет состояние отключённого клиента."""
    assert await postgres.is_healthy() is False
