import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, pool, text
from sqlalchemy.ext.asyncio import create_async_engine

from src.core import settings
from src.infrastructure.postgres import (
    AiCapacityShard,
    AiCapacityTopology,
    AiExecutionCommand,
    AiLlmOperation,
    AiResearchRun,
    AiRunCheckpoint,
    AiRunEvent,
    AiRunEvidence,
    AiRunLease,
    AiRunMetric,
    AiRunResult,
    AiTenantCapacity,
    Base,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# Регистрация всех ORM-моделей.
MODELS = (
    AiLlmOperation,
    AiResearchRun,
    AiRunCheckpoint,
    AiRunEvent,
    AiRunEvidence,
    AiRunResult,
    AiTenantCapacity,
    AiRunMetric,
    AiCapacityShard,
    AiCapacityTopology,
    AiRunLease,
    AiExecutionCommand,
)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Генерирует SQL миграций без подключения к PostgreSQL."""
    context.configure(
        url=settings.postgres_url.render_as_string(
            hide_password=False,
        ),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={
            "paramstyle": "named",
        },
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(
    connection: Connection,
) -> None:
    """Выполняет миграции с корректной транзакционной границей."""
    # Определяем пользователя PostgreSQL.
    session_user = connection.execute(text("SELECT session_user::TEXT")).scalar_one()

    # Миграционный пользователь получает права владельца схемы.
    if session_user == "ai_migrator":
        connection.execute(text("SET ROLE ai_schema_owner"))

    # Завершаем служебную транзакцию до настройки Alembic.
    # SQLAlchemy автоматически открыл её при первом SELECT.
    connection.commit()

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Создаёт подключение и выполняет миграции."""
    engine = create_async_engine(
        settings.postgres_url,
        poolclass=pool.NullPool,
    )

    try:
        async with engine.connect() as connection:
            await connection.run_sync(
                do_run_migrations,
            )

    finally:
        await engine.dispose()


def run_migrations_online() -> None:
    """Запускает асинхронное выполнение миграций."""
    asyncio.run(
        run_async_migrations(),
    )


if context.is_offline_mode():
    run_migrations_offline()

else:
    run_migrations_online()
