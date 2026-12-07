import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from secrets import token_hex
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.application.schemas.research_request import CancelRunDTO
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import ResearchNotFoundError
from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.identity import ServiceIdentity
from src.infrastructure.postgres.adapters.transactional_cancellation import (
    TransactionalCancellationAdapter,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import set_role_password
from tests.helpers.finalization import (
    prepare_finalization_database,
    read_research_state,
)
from tests.helpers.postgres_migrations import postgres_config
from tests.integration.test_scheduler_repository import seed_tenant

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


TENANT_ID = 125

USER_ID = 408


@pytest.fixture
def backend_security_context() -> SecurityContext:
    """Создаёт подтверждённый контекст безопасности Backend Service."""
    return SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=TENANT_ID,
            user_id=USER_ID,
        ),
    )


@asynccontextmanager
async def open_runtime_session_factory(
    *,
    database: str,
    role: PostgresRuntimeRole,
    password: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Открывает соединения под настоящей PostgreSQL runtime-ролью."""
    config = postgres_config()

    engine = create_async_engine(
        URL.create(
            drivername="postgresql+asyncpg",
            username=role.value,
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


@pytest_asyncio.fixture
async def cancellation_database(
    migration_database,
):
    """Подготавливает защищённую БД и credentials для API."""
    async with prepare_finalization_database(
        migration_database,
    ) as (
        connection,
        _,
        _,
    ):
        password = token_hex(32)

        await set_role_password(
            connection,
            role=PostgresRuntimeRole.API,
            password=password,
        )

        try:
            yield (
                migration_database,
                connection,
                password,
            )

        finally:
            await set_role_password(
                connection,
                role=PostgresRuntimeRole.API,
                password=None,
            )


@pytest_asyncio.fixture
async def cancellation_adapter(
    cancellation_database,
):
    """Создаёт адаптер отмены под настоящей API-ролью."""
    database, _, password = cancellation_database

    async with open_runtime_session_factory(
        database=database,
        role=PostgresRuntimeRole.API,
        password=password,
    ) as factory:
        yield TransactionalCancellationAdapter(
            session_factory=factory,
        )


@pytest_asyncio.fixture
async def accepted_run(
    cancellation_database,
):
    """Создаёт ожидающее исследование."""
    _, connection, _ = cancellation_database

    return await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )


async def test_cancel_accepted_research(
    cancellation_database,
    cancellation_adapter,
    accepted_run,
    backend_security_context,
):
    """Регистрирует отмену без преждевременного освобождения Capacity."""
    _, connection, _ = cancellation_database

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    request = CancelRunDTO(
        run_id=accepted_run,
        identity=backend_security_context.research_identity,
    )

    response = await cancellation_adapter.request_cancel(
        request,
        security_context=backend_security_context,
    )

    assert response.status == ResearchStatus.ACCEPTED

    assert response.cancel_requested is True

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert after["run"]["status"] == "accepted"

    assert after["run"]["cancel_requested"] is True

    assert after["run"]["cancel_requested_at"] is not None

    assert after["run"]["event_seq"] == before["run"]["event_seq"] + 1

    assert after["tenant"] == before["tenant"]

    assert after["shard"] == before["shard"]

    assert after["lease"] is None

    assert after["result"] is None

    assert len(after["events"]) == len(before["events"]) + 1


async def test_cancel_request_is_idempotent(
    cancellation_database,
    cancellation_adapter,
    accepted_run,
    backend_security_context,
):
    """Повторная отмена не создаёт дополнительных изменений."""
    _, connection, _ = cancellation_database

    request = CancelRunDTO(
        run_id=accepted_run,
        identity=backend_security_context.research_identity,
    )

    first_response = await cancellation_adapter.request_cancel(
        request,
        security_context=backend_security_context,
    )

    first_state = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    second_response = await cancellation_adapter.request_cancel(
        request,
        security_context=backend_security_context,
    )

    second_state = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert first_response == second_response

    assert first_state == second_state


async def test_concurrent_cancel_requests(
    cancellation_database,
    cancellation_adapter,
    accepted_run,
    backend_security_context,
):
    """Гарантирует единственное изменение при конкурентных запросах."""
    _, connection, _ = cancellation_database

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    request = CancelRunDTO(
        run_id=accepted_run,
        identity=backend_security_context.research_identity,
    )

    async with asyncio.timeout(10):
        responses = await asyncio.gather(
            *(
                cancellation_adapter.request_cancel(
                    request,
                    security_context=backend_security_context,
                )
                for _ in range(10)
            ),
        )

    assert all(response.cancel_requested for response in responses)

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert after["run"]["event_seq"] == before["run"]["event_seq"] + 1

    assert len(after["events"]) == len(before["events"]) + 1

    assert after["tenant"] == before["tenant"]

    assert after["shard"] == before["shard"]


async def test_cancel_missing_research(
    cancellation_adapter,
    backend_security_context,
):
    """Возвращает Not Found для отсутствующего исследования."""
    request = CancelRunDTO(
        run_id=uuid4(),
        identity=backend_security_context.research_identity,
    )

    with pytest.raises(ResearchNotFoundError):
        await cancellation_adapter.request_cancel(
            request,
            security_context=backend_security_context,
        )


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        (TENANT_ID + 1, USER_ID),
        (TENANT_ID, USER_ID + 1),
        (TENANT_ID + 1, USER_ID + 1),
    ],
)
async def test_cannot_cancel_foreign_research(
    cancellation_database,
    cancellation_adapter,
    accepted_run,
    tenant_id,
    user_id,
):
    """Запрещает отменять исследования другого Tenant или User."""
    _, connection, _ = cancellation_database

    security_context = SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        ),
    )

    request = CancelRunDTO(
        run_id=accepted_run,
        identity=security_context.research_identity,
    )

    before = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    with pytest.raises(ResearchNotFoundError):
        await cancellation_adapter.request_cancel(
            request,
            security_context=security_context,
        )

    after = await read_research_state(
        connection,
        run_id=accepted_run,
    )

    assert after == before

    assert after["run"]["cancel_requested"] is False
