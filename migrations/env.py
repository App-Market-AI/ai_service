import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from src.core import settings
from src.infrastructure.postgres import (
    AiCapacityShard,
    AiCapacityTopology,
    AiGlobalCapacity,
    AiLlmOperation,
    AiResearchRun,
    AiRunCheckpoint,
    AiRunEvent,
    AiRunEvidence,
    AiRunMetric,
    AiRunResult,
    AiTenantCapacity,
    Base,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# Регистрация всех ORM-моделей
MODELS = (
    AiLlmOperation,
    AiResearchRun,
    AiRunCheckpoint,
    AiRunEvent,
    AiRunEvidence,
    AiRunResult,
    AiGlobalCapacity,
    AiTenantCapacity,
    AiRunMetric,
    AiCapacityShard,
    AiCapacityTopology,
)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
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
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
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
    asyncio.run(
        run_async_migrations(),
    )


if context.is_offline_mode():
    run_migrations_offline()

else:
    run_migrations_online()
