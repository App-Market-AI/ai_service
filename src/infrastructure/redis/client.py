import asyncio
from typing import Any

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from src.core import settings
from src.core.settings.redis import RedisSettings
from src.infrastructure.exceptions import (
    ResourceConnectionError,
    ResourceNotInitializedError,
)
from src.observability import get_logger

logger = get_logger(__name__)


class RedisClient:
    """Управляет асинхронным клиентом Redis."""

    def __init__(
        self,
        config: RedisSettings | None = None,
    ) -> None:
        self._config = config if config is not None else settings

        self._client: Redis | None = None

        self._lifecycle_lock = asyncio.Lock()

    @property
    def initialized(self) -> bool:
        """Проверяет наличие инициализированного клиента."""
        return self._client is not None

    @property
    def client(self) -> Redis:
        """Возвращает активный Redis Client."""
        if self._client is None:
            raise ResourceNotInitializedError("Redis client is not initialized")

        return self._client

    def _create_client(self) -> Redis:
        """Создаёт Redis Client с настроенным пулом."""
        config = self._config

        password = (
            config.REDIS_PASSWORD.get_secret_value()
            if config.REDIS_PASSWORD is not None
            else None
        )

        return Redis(
            host=config.REDIS_HOST,
            port=config.REDIS_PORT,
            db=config.REDIS_DB,
            password=password or None,
            decode_responses=True,
            max_connections=config.REDIS_MAX_CONNECTIONS,
            socket_connect_timeout=config.REDIS_CONNECT_TIMEOUT,
            socket_timeout=config.REDIS_SOCKET_TIMEOUT,
            socket_keepalive=True,
            health_check_interval=(config.REDIS_HEALTH_CHECK_INTERVAL),
            retry=Retry(NoBackoff(), 0),
        )

    async def connect(self) -> None:
        """Инициализирует клиент и проверяет доступность Redis."""
        async with self._lifecycle_lock:
            if self.initialized:
                return

            logger.info(
                "redis_connecting",
                dependency="redis",
            )

            client = self._create_client()

            try:
                async with asyncio.timeout(self._config.REDIS_STARTUP_TIMEOUT_SECONDS):
                    healthy = await client.ping()

                if not healthy:
                    raise ResourceConnectionError("Redis health check failed")

            except BaseException:
                try:
                    await client.aclose()

                except Exception:
                    logger.exception("redis_startup_cleanup_failed")

                logger.warning(
                    "redis_connection_failed",
                    dependency="redis",
                )

                raise

            self._client = client

            logger.info(
                "redis_connected",
                dependency="redis",
                healthy=True,
            )

    async def disconnect(self) -> None:
        """Закрывает Redis Client и принадлежащий ему пул."""
        async with self._lifecycle_lock:
            if self._client is None:
                return

            client = self._client

            await client.aclose()

            self._client = None

            logger.info(
                "redis_disconnected",
                dependency="redis",
            )

    async def ping(self) -> bool:
        """Проверяет доступность Redis."""
        async with asyncio.timeout(self._config.REDIS_HEALTH_TIMEOUT_SECONDS):
            return bool(await self.client.ping())

    async def is_healthy(self) -> bool:
        """Возвращает состояние доступности Redis."""
        if not self.initialized:
            return False

        try:
            return await self.ping()

        except (
            RedisError,
            TimeoutError,
            OSError,
            ResourceNotInitializedError,
        ):
            return False

    async def get(self, key: str) -> str | None:
        """Получает строковое значение по ключу."""
        value = await self.client.get(key)

        if isinstance(value, bytes):
            return value.decode("utf-8")

        return value

    async def set(
        self,
        key: str,
        value: Any,
        ttl: int | None = None,
    ) -> bool:
        """Сохраняет значение с опциональным временем жизни."""
        if ttl is not None and ttl <= 0:
            raise ValueError("Redis TTL must be positive")

        return bool(
            await self.client.set(
                name=key,
                value=value,
                ex=ttl,
            )
        )

    async def delete(self, *keys: str) -> int:
        """Удаляет переданные ключи."""
        if not keys:
            return 0

        return await self.client.delete(*keys)

    async def exists(self, key: str) -> bool:
        """Проверяет существование ключа."""
        return bool(await self.client.exists(key))

    async def expire(
        self,
        key: str,
        ttl: int,
    ) -> bool:
        """Устанавливает положительное время жизни ключа."""
        if ttl <= 0:
            raise ValueError("Redis TTL must be positive")

        return bool(
            await self.client.expire(
                key,
                ttl,
            )
        )

    async def increment(
        self,
        key: str,
        amount: int = 1,
    ) -> int:
        """Атомарно изменяет целочисленное значение."""
        return await self.client.incrby(
            key,
            amount,
        )
