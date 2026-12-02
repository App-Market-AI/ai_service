from typing import Any

from redis.asyncio import Redis

from src.core import settings
from src.observability import logger


class RedisClient:
    """
    Асинхронный клиент Redis.
    """

    def __init__(self) -> None:
        self._client: Redis | None = None

    @property
    def client(self) -> Redis:
        """
        Получение активного Redis Client.
        """
        if self._client is None:
            raise RuntimeError("Redis client is not initialized")

        return self._client

    async def connect(self) -> None:
        """
        Инициализация Redis и проверка подключения.
        """
        if self._client is not None:
            return

        password = (
            settings.REDIS_PASSWORD.get_secret_value()
            if settings.REDIS_PASSWORD
            else None
        )

        client = Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            password=password or None,
            decode_responses=True,
            max_connections=settings.REDIS_MAX_CONNECTIONS,
            socket_connect_timeout=5,
            socket_timeout=5,
            socket_keepalive=True,
            health_check_interval=30,
        )

        try:
            await client.ping()
        except BaseException:
            await client.aclose()
            raise

        self._client = client

        await logger.ainfo(
            "redis_connected",
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
        )

    async def disconnect(self) -> None:
        """
        Закрытие Redis и пула подключений.
        """
        if self._client is None:
            return

        client = self._client
        self._client = None

        await client.aclose()

        await logger.ainfo("redis_disconnected")

    async def ping(self) -> bool:
        """
        Проверка доступности Redis.
        """
        return bool(await self.client.ping())

    async def get(self, key: str) -> str | None:
        """
        Получение значения по ключу.
        """
        return await self.client.get(key)

    async def set(
        self,
        key: str,
        value: Any,
        ttl: int | None = None,
    ) -> bool:
        """
        Сохранение значения с опциональным TTL.
        """
        return bool(
            await self.client.set(
                name=key,
                value=value,
                ex=ttl,
            )
        )

    async def delete(self, *keys: str) -> int:
        """
        Удаление ключей.
        """
        if not keys:
            return 0

        return await self.client.delete(*keys)

    async def exists(self, key: str) -> bool:
        """
        Проверка существования ключа.
        """
        return bool(await self.client.exists(key))

    async def expire(self, key: str, ttl: int) -> bool:
        """
        Установка времени жизни ключа.
        """
        return bool(await self.client.expire(key, ttl))

    async def increment(
        self,
        key: str,
        amount: int = 1,
    ) -> int:
        """
        Атомарное увеличение значения.
        """
        return await self.client.incrby(key, amount)
