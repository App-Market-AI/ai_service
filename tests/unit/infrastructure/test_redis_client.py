import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from redis.exceptions import ConnectionError

from src.core import settings
from src.infrastructure.exceptions import (
    ResourceConnectionError,
    ResourceNotInitializedError,
)
from src.infrastructure.redis import RedisClient


@pytest.fixture
def redis_client():
    """Создаёт Redis Client для unit-тестов."""
    return RedisClient(
        config=settings,
    )


@pytest.fixture
def mock_redis():
    """Создаёт тестовый асинхронный Redis Client."""
    client = AsyncMock()

    client.ping.return_value = True

    return client


def test_initial_state(redis_client):
    """Проверяет исходное состояние клиента."""
    assert not redis_client.initialized


def test_client_before_connection(redis_client):
    """Проверяет запрет доступа до подключения."""
    with pytest.raises(ResourceNotInitializedError):
        _ = redis_client.client


@pytest.mark.asyncio
async def test_connect(redis_client, mock_redis):
    """Проверяет успешное подключение Redis."""
    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ):
        await redis_client.connect()

        assert redis_client.initialized

        assert redis_client.client is mock_redis

        mock_redis.ping.assert_awaited_once()

        await redis_client.disconnect()

        mock_redis.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_connect_is_idempotent(
    redis_client,
    mock_redis,
):
    """Проверяет отсутствие повторной инициализации."""
    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ) as create_client:
        await redis_client.connect()
        await redis_client.connect()

        create_client.assert_called_once()

        await redis_client.disconnect()


@pytest.mark.asyncio
async def test_connect_failure_closes_client(
    redis_client,
    mock_redis,
):
    """Проверяет очистку после ошибки подключения."""
    mock_redis.ping.side_effect = ConnectionError("Redis unavailable")

    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ):
        with pytest.raises(ConnectionError):
            await redis_client.connect()

        assert not redis_client.initialized

        mock_redis.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_false_ping_result(
    redis_client,
    mock_redis,
):
    """Проверяет неуспешный ответ PING."""
    mock_redis.ping.return_value = False

    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ):
        with pytest.raises(ResourceConnectionError):
            await redis_client.connect()

        assert not redis_client.initialized

        mock_redis.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_cancelled_connect(
    redis_client,
    mock_redis,
):
    """Проверяет очистку после отмены подключения."""
    mock_redis.ping.side_effect = asyncio.CancelledError

    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ):
        with pytest.raises(asyncio.CancelledError):
            await redis_client.connect()

        assert not redis_client.initialized

        mock_redis.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_concurrent_connect(
    redis_client,
    mock_redis,
):
    """Проверяет конкурентную инициализацию."""
    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ) as create_client:
        await asyncio.gather(
            redis_client.connect(),
            redis_client.connect(),
            redis_client.connect(),
        )

        create_client.assert_called_once()

        await redis_client.disconnect()


@pytest.mark.asyncio
async def test_disconnect_is_idempotent(
    redis_client,
    mock_redis,
):
    """Проверяет повторную остановку Redis Client."""
    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ):
        await redis_client.connect()

        await redis_client.disconnect()
        await redis_client.disconnect()

        mock_redis.aclose.assert_awaited_once()

        assert not redis_client.initialized


@pytest.mark.asyncio
async def test_invalid_ttl(redis_client):
    """Проверяет отклонение некорректного TTL."""
    with pytest.raises(ValueError):
        await redis_client.set(
            "test-key",
            "test-value",
            ttl=0,
        )


@pytest.mark.asyncio
async def test_uninitialized_client_is_unhealthy(
    redis_client,
):
    """Проверяет состояние отключённого Redis Client."""
    assert await redis_client.is_healthy() is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("test-value", "test-value"),
        (b"test-value", "test-value"),
        ("", ""),
        (b"", ""),
        (None, None),
        ("Привет".encode(), "Привет"),
    ],
)
async def test_get_decodes_response(
    redis_client,
    mock_redis,
    value,
    expected,
):
    """Проверяет корректное преобразование ответа Redis."""
    mock_redis.get.return_value = value

    with patch.object(
        redis_client,
        "_create_client",
        return_value=mock_redis,
    ):
        await redis_client.connect()

        try:
            result = await redis_client.get("test-key")

            assert result == expected

            mock_redis.get.assert_awaited_once_with("test-key")

        finally:
            await redis_client.disconnect()
