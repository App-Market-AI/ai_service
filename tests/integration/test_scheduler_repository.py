import os
from decimal import Decimal
from secrets import token_hex

import pytest
import pytest_asyncio
from sqlalchemy import URL, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from src.domain.research.scheduling import SchedulerPolicy
from src.infrastructure.postgres.repositories.scheduler_repository import (
    SchedulerRepository,
)
from tests.helpers.postgres_migrations import (
    connect_database,
    insert_run,
    postgres_config,
    run_alembic,
)
from tests.helpers.postgres_security import (
    configure_scheduler_security,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_SCHEDULER_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def scheduler_database(migration_database):
    """Создаёт изолированную БД с защитой Scheduler."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    admin = await connect_database(
        migration_database,
    )

    try:
        await configure_scheduler_security(admin)

        password = token_hex(32)

        statement = await admin.fetchval(
            """
            SELECT format(
                'ALTER ROLE ai_scheduler PASSWORD %L',
                $1::TEXT
            )
            """,
            password,
        )

        await admin.execute(statement)

        yield migration_database, admin, password

    finally:
        try:
            await admin.execute("ALTER ROLE ai_scheduler PASSWORD NULL")

        finally:
            await admin.close()


@pytest_asyncio.fixture
async def scheduler_session_factory(
    scheduler_database,
):
    """Создаёт настоящее подключение ограниченной роли."""
    database, _, password = scheduler_database

    config = postgres_config()

    engine = create_async_engine(
        URL.create(
            drivername="postgresql+asyncpg",
            username="ai_scheduler",
            password=password,
            host=config["host"],
            port=config["port"],
            database=database,
        ),
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        hide_parameters=True,
    )

    try:
        yield async_sessionmaker(
            engine,
            expire_on_commit=False,
            autoflush=False,
        )

    finally:
        await engine.dispose()


async def seed_tenant(
    connection,
    *,
    tenant_id,
    virtual_runtime=Decimal(0),
    weight=1,
    admission_enabled=True,
):
    """Создаёт tenant с одним ожидающим исследованием."""
    shard_id = tenant_id % 8

    async with connection.transaction():
        await connection.execute(
            """
            INSERT INTO public.ai_tenant_capacity (
                tenant_id,
                shard_id,
                pending_runs,
                active_runs,
                max_active,
                max_pending_admission,
                max_outstanding,
                weight,
                virtual_runtime,
                admission_enabled
            )
            VALUES (
                $1,
                $2,
                1,
                0,
                5,
                20,
                25,
                $3,
                $4,
                $5
            )
            """,
            tenant_id,
            shard_id,
            weight,
            virtual_runtime,
            admission_enabled,
        )

        await connection.execute(
            """
            UPDATE public.ai_capacity_shard
            SET pending_runs = pending_runs + 1
            WHERE shard_id = $1
            """,
            shard_id,
        )

        return await insert_run(
            connection,
            tenant_id=tenant_id,
            user_id=408,
        )


async def find_candidate(session_factory):
    """Выбирает исследование внутри отдельной транзакции."""
    async with session_factory() as session, session.begin():
        repository = SchedulerRepository(session)

        return await repository.find_candidate(
            policy=SchedulerPolicy(),
        )


async def test_scheduler_returns_none_without_work(
    scheduler_session_factory,
):
    """Возвращает None при отсутствии доступной работы."""
    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is None


async def test_scheduler_selects_available_run(
    scheduler_database,
    scheduler_session_factory,
):
    """Выбирает доступное принятое исследование."""
    _, connection, _ = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is not None

    assert result.run_id == run_id

    assert result.tenant_id == 125

    assert result.shard_id == 5

    assert result.attempt == 0

    assert result.max_total_tokens == 50_000


async def test_scheduler_selects_lowest_virtual_runtime(
    scheduler_database,
    scheduler_session_factory,
):
    """Выбирает tenant с меньшим виртуальным временем."""
    _, connection, _ = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
        virtual_runtime=Decimal(100),
    )

    expected_run = await seed_tenant(
        connection,
        tenant_id=126,
        virtual_runtime=Decimal(20),
    )

    candidate = await find_candidate(
        scheduler_session_factory,
    )

    assert candidate is not None

    assert candidate.tenant_id == 126

    assert candidate.run_id == expected_run


async def test_scheduler_breaks_tie_by_tenant_id(
    scheduler_database,
    scheduler_session_factory,
):
    """Выбирает меньший tenant_id при равном vruntime."""
    _, connection, _ = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=126,
        virtual_runtime=Decimal(10),
    )

    expected = await seed_tenant(
        connection,
        tenant_id=125,
        virtual_runtime=Decimal(10),
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is not None

    assert result.run_id == expected


@pytest.mark.parametrize(
    "mutation",
    [
        """
        available_at = clock_timestamp()
            + interval '60 seconds'
        """,
        """
        created_at = statement_timestamp()
            - interval '120 seconds',

        available_at = statement_timestamp()
            - interval '120 seconds',

        deadline_at = statement_timestamp()
            - interval '10 seconds'
        """,
        """
        cancel_requested = TRUE,
        cancel_requested_at = clock_timestamp()
        """,
        """
        attempt = 3,
        fence = 3
        """,
    ],
)
async def test_scheduler_excludes_ineligible_runs(
    scheduler_database,
    scheduler_session_factory,
    mutation,
):
    """Исключает недоступные и завершившие лимит попыток Run."""
    _, connection, _ = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    await connection.execute(
        f"""
        UPDATE public.ai_research_runs
        SET {mutation}
        WHERE run_id = $1
        """,
        run_id,
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is None


async def test_scheduler_skips_tenant_without_eligible_run(
    scheduler_database,
    scheduler_session_factory,
):
    """Не блокирует очередь tenant с недоступным исследованием."""
    _, connection, _ = scheduler_database

    first = await seed_tenant(
        connection,
        tenant_id=125,
        virtual_runtime=Decimal(0),
    )

    second = await seed_tenant(
        connection,
        tenant_id=126,
        virtual_runtime=Decimal(100),
    )

    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET available_at =
            clock_timestamp() + interval '30 seconds'
        WHERE run_id = $1
        """,
        first,
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is not None

    assert result.run_id == second


async def test_scheduler_respects_tenant_active_limit(
    scheduler_database,
    scheduler_session_factory,
):
    """Не выбирает tenant без свободных active slots."""
    _, connection, _ = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    await connection.execute(
        """
        UPDATE public.ai_tenant_capacity
        SET active_runs = max_active
        WHERE tenant_id = 125
        """
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is None


async def test_scheduler_respects_shard_active_limit(
    scheduler_database,
    scheduler_session_factory,
):
    """Не выбирает исследования перегруженного шарда."""
    _, connection, _ = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    await connection.execute(
        """
        UPDATE public.ai_capacity_shard
        SET active_runs = max_active
        WHERE shard_id = 5
        """
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is None


async def test_scheduler_ignores_admission_disabled(
    scheduler_database,
    scheduler_session_factory,
):
    """Продолжает выполнять ранее принятые исследования."""
    _, connection, _ = scheduler_database

    expected = await seed_tenant(
        connection,
        tenant_id=125,
        admission_enabled=False,
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is not None

    assert result.run_id == expected


async def test_scheduler_applies_idle_credit(
    scheduler_database,
    scheduler_session_factory,
):
    """Ограничивает преимущество вернувшегося tenant."""
    _, connection, _ = scheduler_database

    expected = await seed_tenant(
        connection,
        tenant_id=125,
        virtual_runtime=Decimal(0),
    )

    await connection.execute(
        """
        UPDATE public.ai_capacity_shard
        SET scheduler_vruntime = 100
        WHERE shard_id = 5
        """
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is not None

    assert result.run_id == expected

    assert result.virtual_runtime == Decimal(0)

    assert result.scheduler_vruntime == Decimal(100)

    assert result.effective_virtual_runtime == Decimal(95)


async def test_scheduler_selects_oldest_available_run(
    scheduler_database,
    scheduler_session_factory,
):
    """Выбирает исследование с большим временем ожидания."""
    _, connection, _ = scheduler_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    older_run = await insert_run(
        connection,
        tenant_id=125,
        user_id=408,
    )

    await connection.execute(
        """
        WITH db_clock AS MATERIALIZED (
            SELECT clock_timestamp() AS now
        )
        UPDATE public.ai_research_runs
        SET
            created_at = db_clock.now - interval '90 seconds',
            available_at = db_clock.now - interval '90 seconds'
        FROM db_clock
        WHERE run_id = $1
        """,
        older_run,
    )

    await connection.execute(
        """
        UPDATE public.ai_tenant_capacity
        SET pending_runs = pending_runs + 1
        WHERE tenant_id = 125
        """
    )

    await connection.execute(
        """
        UPDATE public.ai_capacity_shard
        SET pending_runs = pending_runs + 1
        WHERE shard_id = 5
        """
    )

    result = await find_candidate(
        scheduler_session_factory,
    )

    assert result is not None

    assert result.run_id == older_run


async def test_scheduler_does_not_mutate_state(
    scheduler_database,
    scheduler_session_factory,
):
    """Предварительный выбор не резервирует capacity."""
    _, connection, _ = scheduler_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
        virtual_runtime=Decimal(10),
    )

    first = await find_candidate(
        scheduler_session_factory,
    )

    second = await find_candidate(
        scheduler_session_factory,
    )

    assert first is not None
    assert second is not None

    assert first.run_id == second.run_id == run_id

    row = await connection.fetchrow(
        """
        SELECT
            pending_runs,
            active_runs,
            virtual_runtime
        FROM public.ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    assert tuple(row) == (
        1,
        0,
        Decimal(10),
    )

    run = await connection.fetchrow(
        """
        SELECT
            status,
            attempt,
            fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert tuple(run) == (
        "accepted",
        0,
        0,
    )


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT request FROM public.ai_research_runs",
        "SELECT user_id FROM public.ai_research_runs",
        "SELECT identity_snapshot FROM public.ai_research_runs",
        "SELECT payload_hash FROM public.ai_research_runs",
        "SELECT * FROM public.ai_run_leases",
        "SELECT * FROM public.ai_run_results",
        "SELECT * FROM public.ai_llm_operations",
        """
        UPDATE public.ai_research_runs
        SET attempt = 1
        """,
        """
        UPDATE public.ai_tenant_capacity
        SET virtual_runtime = 0
        """,
        """
        UPDATE public.ai_capacity_shard
        SET scheduler_vruntime = 0
        """,
        "DELETE FROM public.ai_research_runs",
        "SET ROLE ai_schema_owner",
    ],
)
async def test_scheduler_rejects_unauthorized_operations(
    scheduler_session_factory,
    statement,
):
    """Запрещает чтение чувствительных данных и изменение Registry."""
    async with scheduler_session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await session.execute(text(statement))

    assert exc.value.orig.sqlstate == "42501"


async def test_scheduler_uses_real_login(
    scheduler_session_factory,
):
    """Проверяет PostgreSQL login identity Scheduler."""
    async with scheduler_session_factory() as session, session.begin():
        result = await session.execute(
            text(
                """
                    SELECT
                        session_user::TEXT,
                        current_user::TEXT,
                        current_setting('row_security')
                    """
            )
        )

        assert tuple(result.one()) == (
            "ai_scheduler",
            "ai_scheduler",
            "on",
        )
