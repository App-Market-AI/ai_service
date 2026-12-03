import asyncio
from uuid import uuid4

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


async def test_redis_connection(redis_client):
    """Проверяет реальное подключение Redis."""
    assert redis_client.initialized

    assert await redis_client.ping()

    assert await redis_client.is_healthy()


async def test_set_and_get(redis_client):
    """Проверяет сохранение и получение значения."""
    key = f"test:{uuid4()}"

    try:
        assert await redis_client.set(
            key,
            "test-value",
            ttl=30,
        )

        assert await redis_client.get(key) == "test-value"

    finally:
        await redis_client.delete(key)


async def test_missing_key(redis_client):
    """Проверяет получение отсутствующего значения."""
    key = f"test:{uuid4()}"

    assert await redis_client.get(key) is None


async def test_exists_and_delete(redis_client):
    """Проверяет существование и удаление ключа."""
    key = f"test:{uuid4()}"

    try:
        await redis_client.set(
            key,
            "value",
            ttl=30,
        )

        assert await redis_client.exists(key)

        assert await redis_client.delete(key) == 1

        assert not await redis_client.exists(key)

    finally:
        await redis_client.delete(key)


async def test_expiration(redis_client):
    """Проверяет автоматическое удаление ключа по TTL."""
    key = f"test:{uuid4()}"

    try:
        await redis_client.set(
            key,
            "value",
            ttl=1,
        )

        async with asyncio.timeout(3):
            while await redis_client.exists(key):
                await asyncio.sleep(0.05)

        assert await redis_client.get(key) is None

    finally:
        await redis_client.delete(key)


async def test_atomic_increment(redis_client):
    """Проверяет конкурентное атомарное изменение значения."""
    key = f"test:{uuid4()}"

    try:
        await redis_client.set(
            key,
            0,
            ttl=30,
        )

        semaphore = asyncio.Semaphore(5)

        async def increment():
            async with semaphore:
                await redis_client.increment(key)

        await asyncio.gather(*(increment() for _ in range(100)))

        assert await redis_client.get(key) == "100"

    finally:
        await redis_client.delete(key)


async def test_empty_delete(redis_client):
    """Проверяет удаление пустого списка ключей."""
    assert await redis_client.delete() == 0


async def test_reconnect(redis_client):
    """Проверяет повторное подключение Redis."""
    await redis_client.disconnect()

    assert not redis_client.initialized

    await redis_client.connect()

    assert redis_client.initialized

    assert await redis_client.ping()


async def test_disconnect(redis_client):
    """Проверяет корректную остановку Redis."""
    await redis_client.disconnect()

    assert not redis_client.initialized

    assert await redis_client.is_healthy() is False
