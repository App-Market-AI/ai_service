import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


async def test_postgres_connection(postgres):
    """Проверяет реальное подключение PostgreSQL."""
    assert postgres.initialized

    assert await postgres.ping()

    assert await postgres.is_healthy()


async def test_postgres_session(postgres):
    """Проверяет выполнение запроса через AsyncSession."""
    async with postgres.session_factory() as session:
        result = await session.execute(text("SELECT 1"))

        assert result.scalar_one() == 1


async def test_session_isolation(postgres):
    """Проверяет создание независимых сессий."""
    async with (
        postgres.session_factory() as first,
        postgres.session_factory() as second,
    ):
        assert first is not second

        first_result = await first.execute(text("SELECT pg_backend_pid()"))

        second_result = await second.execute(text("SELECT pg_backend_pid()"))

        assert first_result.scalar_one() != second_result.scalar_one()


async def test_transaction_commit(postgres):
    """Проверяет сохранение данных после COMMIT."""
    table = f"test_commit_{uuid4().hex}"

    try:
        async with postgres.engine.begin() as connection:
            await connection.execute(
                text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
            )

        async with postgres.session_factory.begin() as session:
            await session.execute(text(f"INSERT INTO {table} (id) VALUES (1)"))

        async with postgres.session_factory() as session:
            result = await session.execute(text(f"SELECT COUNT(*) FROM {table}"))

            assert result.scalar_one() == 1

    finally:
        async with postgres.engine.begin() as connection:
            await connection.execute(text(f"DROP TABLE IF EXISTS {table}"))


async def test_transaction_rollback(postgres):
    """Проверяет откат незавершённой транзакции."""
    table = f"test_rollback_{uuid4().hex}"

    try:
        async with postgres.engine.begin() as connection:
            await connection.execute(
                text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
            )

        with pytest.raises(RuntimeError):
            async with postgres.session_factory.begin() as session:
                await session.execute(text(f"INSERT INTO {table} (id) VALUES (1)"))

                raise RuntimeError("Force transaction rollback")

        async with postgres.session_factory() as session:
            result = await session.execute(text(f"SELECT COUNT(*) FROM {table}"))

            assert result.scalar_one() == 0

    finally:
        async with postgres.engine.begin() as connection:
            await connection.execute(text(f"DROP TABLE IF EXISTS {table}"))


async def test_statement_timeout_configuration(postgres):
    """Проверяет применение серверного Statement Timeout."""
    async with postgres.session_factory() as session:
        result = await session.execute(text("SHOW statement_timeout"))

        assert result.scalar_one() == "2s"


async def test_lock_timeout_configuration(postgres):
    """Проверяет применение серверного Lock Timeout."""
    async with postgres.session_factory() as session:
        result = await session.execute(text("SHOW lock_timeout"))

        assert result.scalar_one() == "500ms"


async def test_statement_timeout(postgres):
    """Проверяет отмену длительного SQL-запроса."""
    async with postgres.session_factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            await session.execute(text("SELECT pg_sleep(10)"))

        assert exc_info.value.orig.sqlstate == "57014"

        await session.rollback()

    assert await postgres.ping()


async def test_lock_timeout(postgres):
    """Проверяет ограничение ожидания блокировки строки."""
    table = f"test_lock_{uuid4().hex}"

    try:
        async with postgres.engine.begin() as connection:
            await connection.execute(
                text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, value INTEGER)")
            )

            await connection.execute(
                text(f"INSERT INTO {table} (id, value) VALUES (1, 0)")
            )

        async with postgres.session_factory.begin() as first:
            await first.execute(text(f"SELECT * FROM {table} WHERE id = 1 FOR UPDATE"))

            async with postgres.session_factory() as second:
                with pytest.raises(DBAPIError) as exc_info:
                    await second.execute(
                        text(f"UPDATE {table} SET value = 1 WHERE id = 1")
                    )

                assert exc_info.value.orig.sqlstate == "55P03"

                await second.rollback()

    finally:
        async with postgres.engine.begin() as connection:
            await connection.execute(text(f"DROP TABLE IF EXISTS {table}"))


async def test_pool_reuse(postgres):
    """Проверяет повторное использование соединения."""
    async with postgres.engine.connect() as connection:
        result = await connection.execute(text("SELECT pg_backend_pid()"))

        first_pid = result.scalar_one()

    async with postgres.engine.connect() as connection:
        result = await connection.execute(text("SELECT pg_backend_pid()"))

        second_pid = result.scalar_one()

    assert first_pid == second_pid


async def test_pool_exhaustion(postgres):
    """Проверяет таймаут ожидания свободного соединения."""
    async with (
        postgres.engine.connect(),
        postgres.engine.connect(),
    ):
        with pytest.raises(SQLAlchemyTimeoutError):
            async with postgres.engine.connect():
                pytest.fail("Pool limit must be respected")


async def test_query_cancellation(postgres):
    """Проверяет освобождение соединения после отмены SQL."""

    async def execute_query():
        async with postgres.session_factory() as session:
            await session.execute(text("SELECT pg_sleep(10)"))

    task = asyncio.create_task(execute_query())

    await asyncio.sleep(0.1)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert await postgres.ping()

    assert postgres.engine.pool.checkedout() == 0


async def test_reconnect(postgres):
    """Проверяет повторную инициализацию после остановки."""
    await postgres.disconnect()

    assert not postgres.initialized

    await postgres.connect()

    assert postgres.initialized

    assert await postgres.ping()


async def test_no_checked_out_connections(postgres):
    """Проверяет возврат соединений в пул."""
    async with postgres.session_factory() as session:
        await session.execute(text("SELECT 1"))

    assert postgres.engine.pool.checkedout() == 0
