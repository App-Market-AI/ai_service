import asyncio
import os

import pytest
import pytest_asyncio
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from src.domain.research.identity import ResearchIdentity
from src.domain.research.persistence_errors import (
    UnitOfWorkStateError,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.identity import ServiceIdentity
from src.infrastructure.postgres.secure_unit_of_work import (
    SecureApplicationPostgresUnitOfWork,
    SecureApplicationPostgresUnitOfWorkFactory,
)
from src.infrastructure.postgres.security_context import (
    DatabaseSecurityContext,
    DatabaseSecurityContextError,
    PostgresSecurityContextBinder,
)
from src.infrastructure.postgres.unit_of_work import (
    PostgresUnitOfWorkFactory,
)
from tests.helpers.postgres_migrations import (
    connect_database,
    postgres_config,
    run_alembic,
)
from tests.helpers.postgres_security import (
    configure_postgres_security,
)
from tests.helpers.research import (
    build_research,
    persist_research,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_TRANSACTION_SECURITY_TESTS") != "1",
        reason="Transaction security requires isolated PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def secured_database(migration_database):
    """Подготавливает изолированную БД с полной RLS-защитой."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await configure_postgres_security(
            connection,
            include_child_tables=True,
        )

        yield migration_database

    finally:
        await connection.close()


@pytest_asyncio.fixture
async def security_session_factory(secured_database):
    """Создаёт пул с одним физическим соединением."""
    config = postgres_config()

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=config["user"],
        password=config["password"],
        host=config["host"],
        port=config["port"],
        database=secured_database,
    )

    engine = create_async_engine(
        url,
        pool_size=1,
        max_overflow=0,
        pool_timeout=5,
        pool_pre_ping=True,
        echo=False,
    )

    factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
        autoflush=False,
    )

    try:
        yield factory

    finally:
        await engine.dispose()


async def assume_api_role(session):
    """Устанавливает тестовую session identity API."""
    await session.execute(text("SET LOCAL SESSION AUTHORIZATION ai_api"))


def build_database_context(
    tenant_id: int,
    user_id: int,
) -> DatabaseSecurityContext:
    """Создаёт тестовый контекст безопасности."""
    return DatabaseSecurityContext(
        identity=ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        ),
    )


async def read_database_context(session):
    """Получает действующий PostgreSQL Context."""
    result = await session.execute(
        text(
            """
            SELECT
                ai_security.current_tenant_id() AS tenant_id,
                ai_security.current_user_id() AS user_id
            """
        )
    )

    row = result.one()

    return row.tenant_id, row.user_id


async def visible_run_ids(session):
    """Возвращает Run, доступные через текущие RLS policies."""
    result = await session.execute(
        text(
            """
            SELECT run_id
            FROM public.ai_research_runs
            """
        )
    )

    return set(result.scalars().all())


async def get_backend_pid(session):
    """Возвращает PID физического PostgreSQL-соединения."""
    result = await session.execute(text("SELECT pg_backend_pid()"))

    return result.scalar_one()


@pytest_asyncio.fixture
async def secured_research_rows(
    security_session_factory,
):
    """Создаёт валидные исследования разных tenant и пользователей."""
    uow_factory = PostgresUnitOfWorkFactory(
        security_session_factory,
        statement_timeout_ms=2000,
        lock_timeout_ms=500,
        retention_days=30,
    )

    identities = (
        (125, 408),
        (125, 409),
        (126, 408),
    )

    run_ids = []

    for tenant_id, user_id in identities:
        run = build_research(
            tenant_id=tenant_id,
            user_id=user_id,
        )

        await persist_research(
            uow_factory,
            run,
        )

        run_ids.append(run.run_id)

    return tuple(run_ids)


async def test_postgres_security_context_binding(
    security_session_factory,
    secured_research_rows,
):
    """Устанавливает доверенный контекст реальной транзакции."""
    first, _, _ = secured_research_rows

    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        await PostgresSecurityContextBinder.bind(
            session,
            build_database_context(125, 408),
        )

        assert await read_database_context(
            session,
        ) == (125, 408)

        assert await visible_run_ids(
            session,
        ) == {first}


@pytest.mark.parametrize(
    "completion",
    [
        "commit",
        "rollback",
    ],
)
async def test_database_context_cleared_after_transaction(
    security_session_factory,
    secured_research_rows,
    completion,
):
    """Очищает Security Context после завершения транзакции."""
    first, second, _ = secured_research_rows

    async with security_session_factory() as session:
        await session.begin()

        await assume_api_role(session)

        first_pid = await get_backend_pid(session)

        await PostgresSecurityContextBinder.bind(
            session,
            build_database_context(125, 408),
        )

        assert await visible_run_ids(session) == {first}

        if completion == "commit":
            await session.commit()

        else:
            await session.rollback()

    # Повторно используем соединение без Security Context.
    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        second_pid = await get_backend_pid(session)

        assert second_pid == first_pid

        assert await read_database_context(
            session,
        ) == (None, None)

        assert await visible_run_ids(session) == set()

    # То же физическое соединение, но другой пользователь.
    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        third_pid = await get_backend_pid(session)

        assert third_pid == first_pid

        await PostgresSecurityContextBinder.bind(
            session,
            build_database_context(125, 409),
        )

        assert await read_database_context(
            session,
        ) == (125, 409)

        assert await visible_run_ids(session) == {second}


async def test_database_context_cleared_after_exception(
    security_session_factory,
    secured_research_rows,
):
    """Очищает контекст после исключения внутри транзакции."""
    first, _, _ = secured_research_rows

    with pytest.raises(
        RuntimeError,
        match="Simulated application failure",
    ):
        async with security_session_factory() as session, session.begin():
            await assume_api_role(session)

            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(125, 408),
            )

            assert await visible_run_ids(
                session,
            ) == {first}

            raise RuntimeError("Simulated application failure")

    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        assert await read_database_context(
            session,
        ) == (None, None)

        assert (
            await visible_run_ids(
                session,
            )
            == set()
        )


async def test_concurrent_database_security_contexts(
    security_session_factory,
    secured_research_rows,
):
    """Изолирует конкурентные запросы разных пользователей."""
    first, second, third = secured_research_rows

    scenarios = (
        (125, 408, first),
        (125, 409, second),
        (126, 408, third),
    ) * 5

    async def execute(
        tenant_id,
        user_id,
        expected_run_id,
    ):
        async with security_session_factory() as session, session.begin():
            await assume_api_role(session)

            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(
                    tenant_id,
                    user_id,
                ),
            )

            before = await read_database_context(
                session,
            )

            assert before == (
                tenant_id,
                user_id,
            )

            assert await visible_run_ids(
                session,
            ) == {expected_run_id}

            await asyncio.sleep(0.01)

            after = await read_database_context(
                session,
            )

            assert after == before

            assert await visible_run_ids(
                session,
            ) == {expected_run_id}

            return await get_backend_pid(
                session,
            )

    results = await asyncio.gather(
        *(
            execute(
                tenant_id,
                user_id,
                expected_run_id,
            )
            for tenant_id, user_id, expected_run_id in scenarios
        )
    )

    assert len(results) == 15

    assert len(set(results)) == 1


async def test_database_context_cleared_after_cancellation(
    security_session_factory,
    secured_research_rows,
):
    """Очищает контекст после отмены asyncio task."""
    entered = asyncio.Event()

    blocker = asyncio.Event()

    async def execute():
        async with security_session_factory() as session, session.begin():
            await assume_api_role(session)

            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(125, 408),
            )

            entered.set()

            await blocker.wait()

    task = asyncio.create_task(execute())

    try:
        await asyncio.wait_for(
            entered.wait(),
            timeout=5,
        )

        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

    finally:
        if not task.done():
            task.cancel()

            await asyncio.gather(
                task,
                return_exceptions=True,
            )

    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        assert await read_database_context(
            session,
        ) == (None, None)

        assert (
            await visible_run_ids(
                session,
            )
            == set()
        )


async def test_security_binding_rejects_admin_connection(
    security_session_factory,
):
    """Запрещает использование административного подключения."""
    async with security_session_factory() as session, session.begin():
        with pytest.raises(
            DatabaseSecurityContextError,
            match="Unexpected database runtime role",
        ):
            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(125, 408),
            )


async def test_security_binding_rejects_admin_set_role(
    security_session_factory,
):
    """Не допускает подмену runtime-подключения через SET ROLE."""
    async with security_session_factory() as session, session.begin():
        await session.execute(text("SET LOCAL ROLE ai_api"))

        with pytest.raises(
            DatabaseSecurityContextError,
            match="Unexpected database runtime role",
        ):
            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(125, 408),
            )


async def test_security_binding_requires_row_security(
    security_session_factory,
):
    """Отклоняет транзакцию с выключенным row_security."""
    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        await session.execute(text("SET LOCAL row_security = off"))

        with pytest.raises(
            DatabaseSecurityContextError,
            match="Database row security is disabled",
        ):
            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(125, 408),
            )


async def test_security_context_survives_savepoint_rollback(
    security_session_factory,
    secured_research_rows,
):
    """Сохраняет контекст корневой транзакции после Savepoint."""
    first, _, _ = secured_research_rows

    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        await PostgresSecurityContextBinder.bind(
            session,
            build_database_context(125, 408),
        )

        savepoint = await session.begin_nested()

        assert await visible_run_ids(
            session,
        ) == {first}

        await savepoint.rollback()

        assert await read_database_context(
            session,
        ) == (125, 408)

        assert await visible_run_ids(
            session,
        ) == {first}


class LocalSecureUnitOfWork(
    SecureApplicationPostgresUnitOfWork,
):
    """Адаптирует защищённый UoW к тестовому PostgreSQL Pool."""

    async def _initialize_transaction(self, session):
        """Переключает тестовую роль перед установкой контекста."""
        await assume_api_role(session)

        await super()._initialize_transaction(session)


def build_backend_security_context(
    tenant_id: int,
    user_id: int,
) -> SecurityContext:
    """Создаёт тестовый контекст аутентифицированного Backend."""
    return SecurityContext.for_backend(
        service=ServiceIdentity(
            service_kind=ServiceKind.BACKEND,
            subject="backend-service",
        ),
        identity=ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        ),
    )


@pytest.fixture
def secure_uow_factory(
    security_session_factory,
):
    """Создаёт тестовые UoW с настоящим Security Binder."""

    def create(
        *,
        security_context: SecurityContext,
    ):
        return LocalSecureUnitOfWork(
            session_factory=security_session_factory,
            security_context=security_context,
        )

    return create


async def test_secure_uow_reads_owned_research(
    secure_uow_factory,
    secured_research_rows,
):
    """Читает собственный Run через защищённый Repository."""
    first, _, _ = secured_research_rows

    security_context = build_backend_security_context(
        125,
        408,
    )

    async with secure_uow_factory(
        security_context=security_context,
    ) as uow:
        run = await uow.research.get(
            run_id=first,
            identity=ResearchIdentity(
                tenant_id=125,
                user_id=408,
            ),
        )

    assert run is not None

    assert run.run_id == first

    assert run.tenant_id == 125

    assert run.user_id == 408


@pytest.mark.parametrize(
    ("tenant_id", "user_id", "run_index"),
    [
        (125, 409, 1),
        (126, 408, 2),
    ],
)
async def test_secure_uow_blocks_foreign_repository_identity(
    secure_uow_factory,
    secured_research_rows,
    tenant_id,
    user_id,
    run_index,
):
    """Не раскрывает чужой Run при подмене Repository identity."""
    security_context = build_backend_security_context(
        125,
        408,
    )

    foreign_run_id = secured_research_rows[run_index]

    async with secure_uow_factory(
        security_context=security_context,
    ) as uow:
        run = await uow.research.get(
            run_id=foreign_run_id,
            identity=ResearchIdentity(
                tenant_id=tenant_id,
                user_id=user_id,
            ),
        )

    assert run is None


async def test_secure_uow_isolates_sequential_users(
    secure_uow_factory,
    secured_research_rows,
):
    """Изолирует пользовательские транзакции одного пула."""
    first, second, third = secured_research_rows

    scenarios = (
        (125, 408, first),
        (125, 409, second),
        (126, 408, third),
    )

    for tenant_id, user_id, run_id in scenarios:
        context = build_backend_security_context(
            tenant_id,
            user_id,
        )

        async with secure_uow_factory(
            security_context=context,
        ) as uow:
            run = await uow.research.get(
                run_id=run_id,
                identity=ResearchIdentity(
                    tenant_id=tenant_id,
                    user_id=user_id,
                ),
            )

            assert run is not None

            assert run.run_id == run_id

            await uow.commit()


async def test_secure_uow_rejects_administrative_pool(
    security_session_factory,
):
    """Отклоняет административный пул подключений."""
    factory = SecureApplicationPostgresUnitOfWorkFactory(
        session_factory=security_session_factory,
    )

    context = build_backend_security_context(
        125,
        408,
    )

    uow = factory(
        security_context=context,
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Unexpected database runtime role",
    ):
        async with uow:
            pytest.fail("Administrative pool must be rejected")

    with pytest.raises(UnitOfWorkStateError):
        _ = uow.research


async def test_concurrent_secure_units_of_work(
    secure_uow_factory,
    secured_research_rows,
):
    """Изолирует параллельные прикладные транзакции."""
    first, second, third = secured_research_rows

    scenarios = (
        (125, 408, first),
        (125, 409, second),
        (126, 408, third),
    ) * 5

    async def execute(
        tenant_id,
        user_id,
        expected_run_id,
    ):
        context = build_backend_security_context(
            tenant_id,
            user_id,
        )

        identity = ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        )

        async with secure_uow_factory(
            security_context=context,
        ) as uow:
            first_snapshot = await uow.research.get(
                run_id=expected_run_id,
                identity=identity,
            )

            assert first_snapshot is not None

            await asyncio.sleep(0.01)

            second_snapshot = await uow.research.get(
                run_id=expected_run_id,
                identity=identity,
            )

            assert second_snapshot == first_snapshot

            await uow.commit()

            return first_snapshot.run_id

    results = await asyncio.gather(
        *(
            execute(
                tenant_id,
                user_id,
                expected_run_id,
            )
            for tenant_id, user_id, expected_run_id in scenarios
        )
    )

    assert results == [run_id for _, _, run_id in scenarios]


async def test_database_security_context_cannot_change_in_transaction(
    security_session_factory,
    secured_research_rows,
):
    """Запрещает смену identity внутри открытой транзакции."""
    first, _, _ = secured_research_rows

    async with security_session_factory() as session, session.begin():
        await assume_api_role(session)

        await PostgresSecurityContextBinder.bind(
            session,
            build_database_context(
                125,
                408,
            ),
        )

        with pytest.raises(
            DatabaseSecurityContextError,
            match="Database security context is already bound",
        ):
            await PostgresSecurityContextBinder.bind(
                session,
                build_database_context(
                    126,
                    408,
                ),
            )

        assert await read_database_context(
            session,
        ) == (125, 408)

        assert await visible_run_ids(
            session,
        ) == {first}
