from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from secrets import token_hex
from uuid import UUID, uuid4

import asyncpg
from sqlalchemy import URL

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
    ClaimResearchResponseDTO,
)
from src.application.services.claim_request_hash import (
    calculate_claim_request_hash,
)
from src.domain.research.heartbeat import HeartbeatPolicy
from src.domain.research.scheduling import SchedulerPolicy
from src.infrastructure.postgres.adapters.transactional_claim import (
    TransactionalClaimAdapter,
)
from src.infrastructure.postgres.adapters.transactional_heartbeat import (
    TransactionalHeartbeatAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
    PostgresRuntimePoolConfig,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.postgres_migrations import (
    connect_database,
    postgres_config,
    run_alembic,
)
from tests.helpers.postgres_security import (
    configure_claim_security,
)


def build_claim(
    *,
    worker_id: str = "worker-01",
    max_n: int = 10,
    claim_request_id: UUID | None = None,
) -> ClaimResearchDTO:
    """Создаёт тестовую команду Claim."""
    return ClaimResearchDTO(
        worker_id=worker_id,
        claim_request_id=claim_request_id or uuid4(),
        max_n=max_n,
        wait_ms=0,
    )


async def execute_claim(
    adapter: TransactionalClaimAdapter,
    request: ClaimResearchDTO,
    *,
    finalize_empty: bool = True,
) -> ClaimResearchResponseDTO:
    """Выполняет Claim с каноническим request hash."""
    return await adapter.claim_batch(
        request=request,
        request_hash=calculate_claim_request_hash(
            request,
        ),
        finalize_empty=finalize_empty,
    )


async def set_role_password(
    connection: asyncpg.Connection,
    *,
    role: PostgresRuntimeRole,
    password: str | None,
) -> None:
    """Безопасно устанавливает пароль тестовой PostgreSQL-роли."""
    statement = await connection.fetchval(
        """
        SELECT format(
            'ALTER ROLE %I PASSWORD %L',
            $1::TEXT,
            $2::TEXT
        )
        """,
        role.value,
        password,
    )

    await connection.execute(statement)


@asynccontextmanager
async def prepare_execution_database(
    database: str,
    *,
    roles: tuple[PostgresRuntimeRole, ...],
) -> AsyncIterator[
    tuple[
        asyncpg.Connection,
        dict[PostgresRuntimeRole, str],
    ]
]:
    """Подготавливает защищённую БД для execution-тестов."""
    await run_alembic(
        database,
        "upgrade",
        "head",
    )

    connection = await connect_database(database)

    passwords: dict[PostgresRuntimeRole, str] = {}

    try:
        # Настраиваем Registry, Child RLS, Scheduler и Claim.
        await configure_claim_security(connection)

        for role in roles:
            password = token_hex(32)

            await set_role_password(
                connection,
                role=role,
                password=password,
            )

            passwords[role] = password

        yield connection, passwords

    finally:
        try:
            # Завершаем аварийную транзакцию перед очисткой.
            if connection.is_in_transaction():
                await connection.execute("ROLLBACK")

            for role in passwords:
                await set_role_password(
                    connection,
                    role=role,
                    password=None,
                )

        finally:
            await connection.close()


@asynccontextmanager
async def open_execution_pool(
    *,
    database: str,
    role: PostgresRuntimeRole,
    password: str,
    pool_size: int = 5,
) -> AsyncIterator[PostgresRuntimePool]:
    """Открывает пул настоящей ограниченной PostgreSQL-роли."""
    config = postgres_config()

    postgres = PostgresRuntimePool(
        PostgresRuntimePoolConfig(
            url=URL.create(
                drivername="postgresql+asyncpg",
                username=role.value,
                password=password,
                host=config["host"],
                port=config["port"],
                database=database,
            ),
            role=role,
            pool_size=pool_size,
            max_overflow=0,
        ),
    )

    try:
        await postgres.start()

        yield postgres

    finally:
        await postgres.stop()


def create_claim_adapter(
    postgres: PostgresRuntimePool,
) -> TransactionalClaimAdapter:
    """Создаёт адаптер назначения исследований."""
    if postgres.role != PostgresRuntimeRole.CLAIM:
        raise ValueError("Claim requires Claim runtime pool")

    return TransactionalClaimAdapter(
        session_factory=postgres.session_factory,
        scheduler_policy=SchedulerPolicy(),
        lease_seconds=60,
    )


def create_heartbeat_adapter(
    postgres: PostgresRuntimePool,
) -> TransactionalHeartbeatAdapter:
    """Создаёт адаптер продления Worker Lease."""
    if postgres.role != PostgresRuntimeRole.EXECUTION:
        raise ValueError("Heartbeat requires execution runtime pool")

    return TransactionalHeartbeatAdapter(
        session_factory=postgres.session_factory,
        policy=HeartbeatPolicy(
            lease_seconds=60,
        ),
        statement_timeout_ms=2000,
        lock_timeout_ms=500,
    )
