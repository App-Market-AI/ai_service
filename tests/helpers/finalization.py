import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from secrets import token_hex
from uuid import UUID, uuid4

import asyncpg
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationContextDTO,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResultKind,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import set_role_password
from tests.helpers.postgres_migrations import (
    connect_database,
    postgres_config,
    run_alembic,
)
from tests.helpers.postgres_security import (
    configure_finalization_security,
)


@asynccontextmanager
async def prepare_finalization_database(
    database: str,
) -> AsyncIterator[tuple[asyncpg.Connection, str, str]]:
    """Подготавливает защищённую БД для финализации."""
    await run_alembic(
        database,
        "upgrade",
        "head",
    )

    connection = await connect_database(database)

    claim_password = token_hex(32)

    finalization_password = token_hex(32)

    try:
        await configure_finalization_security(
            connection,
        )

        await set_role_password(
            connection,
            role=PostgresRuntimeRole.CLAIM,
            password=claim_password,
        )

        statement = await connection.fetchval(
            """
            SELECT format(
                'ALTER ROLE ai_finalization LOGIN PASSWORD %L',
                $1::TEXT
            )
            """,
            finalization_password,
        )

        await connection.execute(statement)

        yield (
            connection,
            claim_password,
            finalization_password,
        )

    finally:
        try:
            if connection.is_in_transaction():
                await connection.execute("ROLLBACK")

            await connection.execute(
                """
                ALTER ROLE ai_finalization
                NOLOGIN PASSWORD NULL
                """,
            )

            await set_role_password(
                connection,
                role=PostgresRuntimeRole.CLAIM,
                password=None,
            )

        finally:
            await connection.close()


@asynccontextmanager
async def open_finalization_session_factory(
    *,
    database: str,
    password: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Открывает настоящее подключение роли финализации."""
    config = postgres_config()

    engine = create_async_engine(
        URL.create(
            drivername="postgresql+asyncpg",
            username="ai_finalization",
            password=password,
            host=config["host"],
            port=config["port"],
            database=database,
        ),
        pool_size=5,
        max_overflow=0,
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


def build_complete(
    *,
    run_id: UUID,
    tenant_id: int,
    worker_id: str,
    fence: int,
    finalization_request_id: UUID | None = None,
) -> CompleteResearchDTO:
    """Создаёт команду успешной финализации."""
    return CompleteResearchDTO(
        context=ResearchFinalizationContextDTO(
            run_id=run_id,
            tenant_id=tenant_id,
            worker_id=worker_id,
            fence=fence,
            finalization_request_id=(finalization_request_id or uuid4()),
        ),
        result_kind=ResultKind.FULL,
        result_json=json.dumps(
            {
                "answer": "Research completed",
            }
        ),
        result_schema_version=1,
        warnings=("PARTIAL_EVIDENCE",),
    )


def build_fail(
    *,
    run_id: UUID,
    tenant_id: int,
    worker_id: str,
    fence: int,
    finalization_request_id: UUID | None = None,
) -> FailResearchDTO:
    """Создаёт команду завершения исследования с ошибкой."""
    return FailResearchDTO(
        context=ResearchFinalizationContextDTO(
            run_id=run_id,
            tenant_id=tenant_id,
            worker_id=worker_id,
            fence=fence,
            finalization_request_id=(finalization_request_id or uuid4()),
        ),
        error_code=ResearchErrorCode.INTERNAL_ERROR,
    )


async def read_research_state(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
) -> dict:
    """Получает согласованный snapshot состояния исследования."""
    async with connection.transaction(
        isolation="repeatable_read",
        readonly=True,
    ):
        run = await connection.fetchrow(
            """
            SELECT *
            FROM public.ai_research_runs
            WHERE run_id = $1
            """,
            run_id,
        )

        if run is None:
            raise RuntimeError(
                "Test research is missing",
            )

        tenant = await connection.fetchrow(
            """
            SELECT *
            FROM public.ai_tenant_capacity
            WHERE tenant_id = $1
            """,
            run["tenant_id"],
        )

        if tenant is None:
            raise RuntimeError(
                "Test tenant capacity is missing",
            )

        shard = await connection.fetchrow(
            """
            SELECT *
            FROM public.ai_capacity_shard
            WHERE shard_id = $1
            """,
            tenant["shard_id"],
        )

        if shard is None:
            raise RuntimeError(
                "Test shard capacity is missing",
            )

        lease = await connection.fetchrow(
            """
            SELECT *
            FROM public.ai_run_leases
            WHERE run_id = $1
            """,
            run_id,
        )

        result = await connection.fetchrow(
            """
            SELECT *
            FROM public.ai_run_results
            WHERE run_id = $1
            """,
            run_id,
        )

        events = await connection.fetch(
            """
            SELECT *
            FROM public.ai_run_events
            WHERE run_id = $1
            ORDER BY seq
            """,
            run_id,
        )

        return {
            "run": dict(run),
            "tenant": dict(tenant),
            "shard": dict(shard),
            "lease": (dict(lease) if lease is not None else None),
            "result": (dict(result) if result is not None else None),
            "events": [dict(event) for event in events],
        }
