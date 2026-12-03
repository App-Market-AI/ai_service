import os

import pytest
import pytest_asyncio


@pytest.fixture(scope="session", autouse=True)
def require_infrastructure_tests():
    """Разрешает запуск тестов только в специальном окружении."""
    if os.getenv("RUN_INFRASTRUCTURE_TESTS") != "1":
        pytest.skip(
            "Set RUN_INFRASTRUCTURE_TESTS=1 to run infrastructure integration tests"
        )


@pytest.fixture
def postgres_config():
    """Возвращает настройки изолированного PostgreSQL."""
    from src.core.settings.postgres import PostgresSettings

    return PostgresSettings(
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_PORT=25432,
        POSTGRES_DB="ai_test",
        POSTGRES_USER="ai_test",
        POSTGRES_PASSWORD="ai_test_password",
        POSTGRES_POOL_SIZE=2,
        POSTGRES_MAX_OVERFLOW=0,
        POSTGRES_POOL_TIMEOUT=1,
        POSTGRES_CONNECT_TIMEOUT=3,
        POSTGRES_COMMAND_TIMEOUT=5,
        POSTGRES_STATEMENT_TIMEOUT_MS=2000,
        POSTGRES_LOCK_TIMEOUT_MS=500,
    )


@pytest.fixture
def redis_config():
    """Возвращает настройки изолированного Redis."""
    from src.core.settings.redis import RedisSettings

    return RedisSettings(
        REDIS_HOST="127.0.0.1",
        REDIS_PORT=26379,
        REDIS_DB=0,
        REDIS_PASSWORD=None,
        REDIS_MAX_CONNECTIONS=5,
        REDIS_CONNECT_TIMEOUT=2,
        REDIS_SOCKET_TIMEOUT=2,
    )


@pytest_asyncio.fixture
async def postgres(postgres_config):
    """Инициализирует PostgreSQL для интеграционного теста."""
    from src.infrastructure.postgres import PostgresClient

    client = PostgresClient(
        config=postgres_config,
    )

    await client.connect()

    try:
        yield client

    finally:
        await client.disconnect()


@pytest_asyncio.fixture
async def redis_client(redis_config):
    """Инициализирует Redis для интеграционного теста."""
    from src.infrastructure.redis import RedisClient

    client = RedisClient(
        config=redis_config,
    )

    await client.connect()

    try:
        yield client

    finally:
        await client.disconnect()
