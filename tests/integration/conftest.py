import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_RESEARCH_MIGRATION_TESTS") != "1",
        reason="Research migration tests require test PostgreSQL",
    ),
]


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


async def run_alembic(
    database_name: str,
    *arguments: str,
    check: bool = True,
):
    """Запускает Alembic в отдельном процессе."""
    env = os.environ.copy()

    env["POSTGRES_DB"] = database_name

    env["APP_ENV"] = "testing"

    env["APP_ROLE"] = "migrate"

    env["PYTHONPATH"] = os.pathsep.join(
        (
            str(ROOT_DIR),
            str(ROOT_DIR / "src/generated"),
        )
    )

    result = await asyncio.to_thread(
        subprocess.run,
        [
            sys.executable,
            "-m",
            "alembic",
            *arguments,
        ],
        cwd=ROOT_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    if check:
        assert result.returncode == 0, result.stdout + result.stderr

    return result


async def connect_database(database_name: str):
    """Подключается к временной базе миграционного теста."""
    return await asyncpg.connect(
        **postgres_config(),
        database=database_name,
    )
