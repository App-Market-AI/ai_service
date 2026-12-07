from sqlalchemy import URL

from src.core.config import AppSettings
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
    PostgresRuntimePoolConfig,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


def build_postgres_runtime_pool(
    config: AppSettings,
    *,
    role: PostgresRuntimeRole,
) -> PostgresRuntimePool:
    """Создаёт runtime-пул для конкретного процесса."""
    if not config.POSTGRES_RUNTIME_ENABLED:
        raise ValueError("PostgreSQL runtime connections are disabled")

    match role:
        case PostgresRuntimeRole.API:
            password = config.POSTGRES_API_PASSWORD

            pool_size = config.POSTGRES_API_POOL_SIZE

            max_overflow = config.POSTGRES_API_MAX_OVERFLOW

        case PostgresRuntimeRole.EXECUTION:
            password = config.POSTGRES_EXECUTION_PASSWORD

            pool_size = config.POSTGRES_EXECUTION_POOL_SIZE

            max_overflow = config.POSTGRES_EXECUTION_MAX_OVERFLOW

        case PostgresRuntimeRole.MAINTENANCE:
            password = config.POSTGRES_MAINTENANCE_PASSWORD

            pool_size = config.POSTGRES_MAINTENANCE_POOL_SIZE

            max_overflow = config.POSTGRES_MAINTENANCE_MAX_OVERFLOW

        case PostgresRuntimeRole.CLAIM:
            if not config.POSTGRES_CLAIM_ENABLED:
                raise ValueError("PostgreSQL Claim is disabled")

            password = config.POSTGRES_CLAIM_PASSWORD

            pool_size = config.POSTGRES_CLAIM_POOL_SIZE

            max_overflow = config.POSTGRES_CLAIM_MAX_OVERFLOW

        case PostgresRuntimeRole.FINALIZATION:
            if not config.POSTGRES_FINALIZATION_ENABLED:
                raise ValueError(
                    "PostgreSQL Finalization is disabled",
                )

            password = config.POSTGRES_FINALIZATION_PASSWORD

            pool_size = config.POSTGRES_FINALIZATION_POOL_SIZE

            max_overflow = config.POSTGRES_FINALIZATION_MAX_OVERFLOW

        case _:
            raise ValueError("Unsupported PostgreSQL runtime role")

    if password is None:
        raise ValueError("Required PostgreSQL runtime password is missing")

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=role.value,
        password=password.get_secret_value(),
        host=config.POSTGRES_HOST,
        port=config.POSTGRES_PORT,
        database=config.POSTGRES_DB,
    )

    return PostgresRuntimePool(
        PostgresRuntimePoolConfig(
            url=url,
            role=role,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=(config.POSTGRES_RUNTIME_POOL_TIMEOUT_SECONDS),
            pool_recycle=(config.POSTGRES_RUNTIME_POOL_RECYCLE_SECONDS),
        )
    )
