from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.core import settings
from src.observability import logger


class PostgresClient:
    """
    Асинхронный клиент PostgreSQL.
    """

    def __init__(self) -> None:
        self._engine = create_async_engine(
            url=settings.postgres_url,
            pool_size=settings.POSTGRES_POOL_SIZE,
            max_overflow=settings.POSTGRES_MAX_OVERFLOW,
            pool_timeout=settings.POSTGRES_POOL_TIMEOUT,
            pool_recycle=settings.POSTGRES_POOL_RECYCLE,
            pool_pre_ping=True,
            echo=settings.POSTGRES_ECHO,
            hide_parameters=True,
            connect_args={
                "timeout": settings.POSTGRES_CONNECT_TIMEOUT,
                "command_timeout": settings.POSTGRES_COMMAND_TIMEOUT,
            },
        )

        self._session_factory = async_sessionmaker(
            bind=self._engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    @property
    def session_factory(
        self,
    ) -> async_sessionmaker[AsyncSession]:
        return self._session_factory

    async def connect(self) -> None:
        if await self.ping():
            await logger.ainfo(
                "postgres_connected",
                host=settings.POSTGRES_HOST,
                port=settings.POSTGRES_PORT,
            )

    async def disconnect(self) -> None:
        await self._engine.dispose()
        await logger.ainfo("postgres_disconnected")

    async def ping(self) -> bool:
        async with self._engine.connect() as connection:
            result = await connection.execute(text("SELECT 1"))

            return result.scalar_one() == 1
