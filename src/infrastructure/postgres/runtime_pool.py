from dataclasses import dataclass

from sqlalchemy import URL
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
    PostgresRuntimeRoleVerifier,
)


class PostgresRuntimePoolError(RuntimeError):
    """Ошибка состояния runtime-пула PostgreSQL."""


@dataclass(frozen=True, slots=True)
class PostgresRuntimePoolConfig:
    """Содержит параметры создания runtime-пула."""

    url: URL

    role: PostgresRuntimeRole

    pool_size: int

    max_overflow: int

    pool_timeout: float = 5.0

    pool_recycle: int = 1800

    def __post_init__(self) -> None:
        """Проверяет параметры подключения и ограничения пула."""
        if self.url.username != self.role.value:
            raise ValueError("PostgreSQL username does not match runtime role")

        if self.pool_size <= 0:
            raise ValueError("Runtime pool size must be positive")

        if self.max_overflow < 0:
            raise ValueError("Runtime pool overflow cannot be negative")

        if self.pool_timeout <= 0:
            raise ValueError("Runtime pool timeout must be positive")

        if self.pool_recycle <= 0:
            raise ValueError("Runtime pool recycle must be positive")

    @property
    def max_connections(self) -> int:
        """Возвращает максимальное количество соединений."""
        return self.pool_size + self.max_overflow


class PostgresRuntimePool:
    """Управляет жизненным циклом ограниченного PostgreSQL-пула."""

    def __init__(
        self,
        config: PostgresRuntimePoolConfig,
    ) -> None:
        self._config = config

        self._engine: AsyncEngine | None = None

        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def role(self) -> PostgresRuntimeRole:
        """Возвращает роль подключения пула."""
        return self._config.role

    @property
    def initialized(self) -> bool:
        """Проверяет состояние инициализации пула."""
        return self._engine is not None

    @property
    def session_factory(
        self,
    ) -> async_sessionmaker[AsyncSession]:
        """Возвращает фабрику сессий инициализированного пула."""
        factory = self._session_factory

        if factory is None:
            raise PostgresRuntimePoolError("PostgreSQL runtime pool is not initialized")

        return factory

    async def is_healthy(self) -> bool:
        """Проверяет доступность ограниченного PostgreSQL-пула."""
        engine = self._engine

        if engine is None:
            return False

        try:
            async with engine.connect() as connection:
                await PostgresRuntimeRoleVerifier.verify(
                    connection,
                    self._config.role,
                )

            return True

        except SQLAlchemyError, OSError, RuntimeError:
            return False

    async def start(self) -> None:
        """Создаёт пул и проверяет реальное подключение."""
        if self._engine is not None:
            raise PostgresRuntimePoolError(
                "PostgreSQL runtime pool is already initialized"
            )

        engine = create_async_engine(
            self._config.url,
            pool_size=self._config.pool_size,
            max_overflow=self._config.max_overflow,
            pool_timeout=self._config.pool_timeout,
            pool_recycle=self._config.pool_recycle,
            pool_pre_ping=True,
            pool_reset_on_return="rollback",
            echo=False,
            hide_parameters=True,
        )

        try:
            async with engine.connect() as connection:
                await PostgresRuntimeRoleVerifier.verify(
                    connection,
                    self._config.role,
                )

            factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
                autoflush=False,
            )

        except BaseException:
            await engine.dispose()
            raise

        self._engine = engine

        self._session_factory = factory

    async def stop(self) -> None:
        """Освобождает ресурсы runtime-пула."""
        engine = self._engine

        self._session_factory = None

        self._engine = None

        if engine is not None:
            await engine.dispose()
