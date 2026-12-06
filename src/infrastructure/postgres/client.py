import asyncio

from sqlalchemy import literal, select
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.core import settings
from src.core.settings.postgres import PostgresSettings
from src.infrastructure.exceptions import (
    ResourceConnectionError,
    ResourceNotInitializedError,
)
from src.observability import get_logger

logger = get_logger(__name__)


class PostgresClient:
    """Управляет асинхронными подключениями к PostgreSQL."""

    def __init__(
        self,
        config: PostgresSettings | None = None,
    ) -> None:
        self._config = config if config is not None else settings

        self._engine: AsyncEngine | None = None

        self._session_factory: async_sessionmaker[AsyncSession] | None = None

        self._lifecycle_lock = asyncio.Lock()

    @property
    def initialized(self) -> bool:
        """Проверяет наличие инициализированного клиента."""
        return self._engine is not None

    @property
    def engine(self) -> AsyncEngine:
        """Возвращает активный SQLAlchemy Engine."""
        if self._engine is None:
            raise ResourceNotInitializedError("PostgreSQL engine is not initialized")

        return self._engine

    @property
    def session_factory(
        self,
    ) -> async_sessionmaker[AsyncSession]:
        """Возвращает фабрику асинхронных сессий."""
        if self._session_factory is None:
            raise ResourceNotInitializedError(
                "PostgreSQL session factory is not initialized"
            )

        return self._session_factory

    @staticmethod
    def _get_error_code(exc: BaseException) -> str:
        """Возвращает безопасный код ошибки PostgreSQL."""
        if isinstance(exc, DBAPIError):
            sqlstate = getattr(
                exc.orig,
                "sqlstate",
                None,
            )

            if (
                isinstance(sqlstate, str)
                and len(sqlstate) == 5
                and sqlstate.isascii()
                and sqlstate.isalnum()
            ):
                return sqlstate

        if isinstance(exc, TimeoutError):
            return "connection_timeout"

        if isinstance(exc, OSError):
            return "connection_error"

        if isinstance(exc, asyncio.CancelledError):
            return "connection_cancelled"

        return "postgres_connection_failed"

    def _create_engine(self) -> AsyncEngine:
        """Создаёт SQLAlchemy Engine с настроенным пулом."""
        config = self._config

        return create_async_engine(
            url=config.postgres_url,
            pool_size=config.POSTGRES_POOL_SIZE,
            max_overflow=config.POSTGRES_MAX_OVERFLOW,
            pool_timeout=config.POSTGRES_POOL_TIMEOUT,
            pool_recycle=config.POSTGRES_POOL_RECYCLE,
            pool_pre_ping=True,
            pool_use_lifo=True,
            echo=config.POSTGRES_ECHO,
            hide_parameters=True,
            connect_args={
                "timeout": config.POSTGRES_CONNECT_TIMEOUT,
                "command_timeout": config.POSTGRES_COMMAND_TIMEOUT,
                "server_settings": {
                    "application_name": "appmarket-ai",
                    "statement_timeout": str(config.POSTGRES_STATEMENT_TIMEOUT_MS),
                    "lock_timeout": str(config.POSTGRES_LOCK_TIMEOUT_MS),
                },
            },
        )

    @staticmethod
    async def _ping_engine(
        engine: AsyncEngine,
        timeout: float,
    ) -> bool:
        """Проверяет возможность выполнения SQL-запроса."""
        async with asyncio.timeout(timeout):
            async with engine.connect() as connection:
                result = await connection.execute(
                    select(literal(1)),
                )

                value: object = result.scalar_one()

                return isinstance(value, int) and value == 1

    async def connect(self) -> None:
        """Инициализирует клиент и проверяет PostgreSQL."""
        async with self._lifecycle_lock:
            if self.initialized:
                return

            logger.info("postgres_connecting")

            engine = self._create_engine()

            try:
                healthy = await self._ping_engine(
                    engine=engine,
                    timeout=(self._config.POSTGRES_STARTUP_TIMEOUT_SECONDS),
                )

                if not healthy:
                    raise ResourceConnectionError("PostgreSQL health check failed")

                session_factory = async_sessionmaker(
                    bind=engine,
                    class_=AsyncSession,
                    expire_on_commit=False,
                    autoflush=False,
                )

            except BaseException as exc:
                try:
                    await engine.dispose()

                except Exception:
                    logger.exception("postgres_startup_cleanup_failed")

                logger.warning(
                    "postgres_connection_failed",
                    dependency="postgresql",
                    error_type=type(exc).__name__,
                    error_code=self._get_error_code(exc),
                )

                raise

            self._engine = engine
            self._session_factory = session_factory

            logger.info(
                "postgres_connected",
                healthy=True,
                dependency="postgresql",
            )

    async def disconnect(self) -> None:
        """Закрывает пул соединений PostgreSQL."""
        async with self._lifecycle_lock:
            if self._engine is None:
                return

            engine = self._engine

            await engine.dispose()

            self._engine = None
            self._session_factory = None

            logger.info(
                "postgres_disconnected",
                dependency="postgresql",
            )

    async def ping(self) -> bool:
        """Выполняет ограниченную по времени проверку PostgreSQL."""
        return await self._ping_engine(
            engine=self.engine,
            timeout=(self._config.POSTGRES_HEALTH_TIMEOUT_SECONDS),
        )

    async def is_healthy(self) -> bool:
        """Возвращает состояние доступности PostgreSQL."""
        if not self.initialized:
            return False

        try:
            return await self.ping()

        except (
            SQLAlchemyError,
            TimeoutError,
            OSError,
            ResourceNotInitializedError,
        ):
            return False
