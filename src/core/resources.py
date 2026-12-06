import asyncio
from dataclasses import dataclass

from src.infrastructure.postgres import PostgresClient
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
)
from src.infrastructure.redis import RedisClient


@dataclass(frozen=True, slots=True)
class DependencyHealth:
    """Состояние инфраструктурных зависимостей."""

    postgres_healthy: bool

    redis_healthy: bool | None

    redis_required: bool

    @property
    def ready(self) -> bool:
        """Проверяет доступность обязательной инфраструктуры."""
        if not self.postgres_healthy:
            return False

        if self.redis_required:
            return self.redis_healthy is True

        return True


@dataclass(frozen=True, slots=True)
class ApplicationResources:
    """Содержит инфраструктурные ресурсы процесса."""

    postgres: PostgresClient | PostgresRuntimePool

    redis: RedisClient | None = None

    redis_required: bool = False

    async def health(self) -> DependencyHealth:
        """Проверяет состояние инфраструктурных зависимостей."""

        async def check_redis() -> bool | None:
            if self.redis is None:
                return None

            return await self.redis.is_healthy()

        postgres_healthy, redis_healthy = await asyncio.gather(
            self.postgres.is_healthy(),
            check_redis(),
        )

        return DependencyHealth(
            postgres_healthy=postgres_healthy,
            redis_healthy=redis_healthy,
            redis_required=self.redis_required,
        )
