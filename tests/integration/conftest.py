import os
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import (
    prepare_execution_database,
)
from tests.helpers.postgres_migrations import (
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_RESEARCH_MIGRATION_TESTS") != "1",
        reason="Research migration tests require test PostgreSQL",
    ),
]


@pytest.fixture
def cancellation_enabled() -> bool:
    """Определяет необходимость включения защищённого Cancellation API."""
    return False


ROOT_DIR = Path(__file__).resolve().parents[2]

V1_REVISION = "d97dc1c8f76c"

V2_REVISION = "848e0a151030"


def postgres_config() -> dict:
    """Возвращает параметры изолированного PostgreSQL."""
    host = os.environ["POSTGRES_HOST"]
    port = int(os.environ["POSTGRES_PORT"])
    database = os.environ["POSTGRES_DB"]

    # Запрещаем случайный запуск против основной БД.
    if (
        host != "127.0.0.1"
        or port != 25432
        or database != "ai_test"
        or os.getenv("APP_ENV") != "testing"
    ):
        raise RuntimeError("Migration tests require isolated test PostgreSQL")

    return {
        "host": host,
        "port": port,
        "user": os.environ["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
    }


@pytest_asyncio.fixture
async def migration_database():
    """Создаёт временную БД и удаляет её после теста."""
    config = postgres_config()

    database_name = f"ai_migration_{uuid4().hex}"

    admin = await asyncpg.connect(
        **config,
        database="postgres",
    )

    created = False

    try:
        await admin.execute(f'CREATE DATABASE "{database_name}"')

        created = True

        yield database_name

    finally:
        try:
            if created:
                await admin.execute(f'DROP DATABASE "{database_name}" WITH (FORCE)')

        finally:
            await admin.close()


async def connect_database(database_name: str):
    """Подключается к временной базе миграционного теста."""
    return await asyncpg.connect(
        **postgres_config(),
        database=database_name,
    )


@pytest_asyncio.fixture
async def shard_session_factory(
    migration_database,
):
    """Создаёт Session Factory для шардированной capacity schema."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        database=migration_database,
    )

    engine = create_async_engine(
        url,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,
        hide_parameters=True,
    )

    factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    try:
        yield factory

    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def scheduler_database(migration_database):
    """Подготавливает PostgreSQL для многопроцессного Scheduler."""
    async with prepare_execution_database(
        migration_database,
        roles=(PostgresRuntimeRole.CLAIM,),
    ) as (connection, passwords):
        yield (
            migration_database,
            connection,
            passwords[PostgresRuntimeRole.CLAIM],
        )


@pytest.fixture
def execution_server_hooks() -> None:
    """Предоставляет стандартную конфигурацию Execution Server без Fault Injection."""
    return
