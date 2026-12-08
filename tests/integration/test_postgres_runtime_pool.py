import asyncio
import os
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import URL, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from src.application.schemas.research_request import (
    StartResearchDTO,
)
from src.application.use_cases.secure_start_research import (
    SecureStartResearchService,
)
from src.application.use_cases.start_research import (
    StartResearchConfig,
)
from src.core import settings
from src.core.research_policy import create_limits_policy
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import (
    ResearchNotFoundError,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import ResearchLimits
from src.domain.research.persistence_errors import (
    ResearchDuplicateRequestError,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.identity import ServiceIdentity
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
    PostgresRuntimePoolConfig,
    PostgresRuntimePoolError,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
    PostgresRuntimeRoleError,
)
from src.infrastructure.postgres.secure_unit_of_work import (
    SecureApplicationPostgresUnitOfWorkFactory,
)
from src.infrastructure.postgres.unit_of_work import (
    PostgresUnitOfWorkFactory,
)
from tests.helpers.postgres_migrations import (
    connect_database,
    postgres_config,
    run_alembic,
)
from tests.helpers.postgres_runtime import (
    clear_runtime_passwords,
    create_runtime_passwords,
)
from tests.helpers.postgres_security import (
    configure_maintenance_security,
    configure_postgres_security,
)
from tests.helpers.research import (
    TENANT_LIMITS,
    build_research,
    persist_research,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_RUNTIME_POOL_TESTS") != "1",
        reason="Runtime pool tests require isolated PostgreSQL",
    ),
]

STANDARD_RUNTIME_ROLES: tuple[PostgresRuntimeRole, ...] = (
    PostgresRuntimeRole.API,
    PostgresRuntimeRole.EXECUTION,
    PostgresRuntimeRole.MAINTENANCE,
)


@pytest_asyncio.fixture
async def runtime_database(migration_database):
    """Подготавливает защищённую тестовую БД и credentials."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        # Настраиваем базовые PostgreSQL-роли,
        # разрешения и RLS-защиту таблиц.
        await configure_postgres_security(
            connection,
            include_child_tables=True,
        )

        # Настраиваем защиту терминальных переходов,
        # атомарность и ограниченные полномочия Maintenance.
        await configure_maintenance_security(
            connection,
        )

        # Создаём временные credentials после успешного
        # завершения PostgreSQL Security Provisioning.
        passwords = await create_runtime_passwords(
            connection,
        )

        yield migration_database, passwords

    finally:
        try:
            await clear_runtime_passwords(
                connection,
            )

        finally:
            await connection.close()


def build_runtime_url(
    database,
    role,
    password,
):
    """Создаёт URL настоящего runtime-подключения."""
    config = postgres_config()

    return URL.create(
        drivername="postgresql+asyncpg",
        username=role.value,
        password=password,
        host=config["host"],
        port=config["port"],
        database=database,
    )


@pytest_asyncio.fixture
async def runtime_pools(runtime_database):
    """Создаёт отдельные пулы стандартных runtime-ролей."""
    database, passwords = runtime_database

    pools = {}

    try:
        for role in STANDARD_RUNTIME_ROLES:
            pool = PostgresRuntimePool(
                PostgresRuntimePoolConfig(
                    url=build_runtime_url(
                        database,
                        role,
                        passwords[role],
                    ),
                    role=role,
                    pool_size=1,
                    max_overflow=0,
                )
            )

            pools[role] = pool

            await pool.start()

        yield pools

    finally:
        for pool in reversed(tuple(pools.values())):
            await pool.stop()


@pytest.mark.parametrize(
    "role",
    STANDARD_RUNTIME_ROLES,
)
async def test_runtime_pool_uses_real_database_identity(
    runtime_pools,
    role,
):
    """Проверяет реальные login credentials каждой роли."""
    pool = runtime_pools[role]

    async with pool.session_factory() as session, session.begin():
        result = await session.execute(
            text(
                """
                    SELECT
                        session_user::TEXT AS session_role,
                        current_user::TEXT AS current_role
                    """
            )
        )

        row = result.one()

        assert row.session_role == role.value

        assert row.current_role == role.value


async def test_runtime_pool_rejects_invalid_password(
    runtime_database,
):
    """Запрещает подключение с неправильным паролем."""
    database, _ = runtime_database

    pool = PostgresRuntimePool(
        PostgresRuntimePoolConfig(
            url=build_runtime_url(
                database,
                PostgresRuntimeRole.API,
                "incorrect-password",
            ),
            role=PostgresRuntimeRole.API,
            pool_size=1,
            max_overflow=0,
        )
    )

    try:
        with pytest.raises(Exception) as exc:
            await pool.start()

        # asyncpg может вернуть ошибку аутентификации напрямую,
        # либо через SQLAlchemy в зависимости от версии драйвера.
        error = exc.value

        original = getattr(error, "orig", error)

        assert getattr(original, "sqlstate", None) == "28P01"

        assert not pool.initialized

    finally:
        await pool.stop()


@pytest.mark.parametrize(
    "role",
    STANDARD_RUNTIME_ROLES,
)
async def test_runtime_pool_cannot_assume_schema_owner(
    runtime_pools,
    role,
):
    """Запрещает runtime получить привилегии владельца."""
    pool = runtime_pools[role]

    async with pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await session.execute(text("SET ROLE ai_schema_owner"))

    assert exc.value.orig.sqlstate == "42501"


@pytest.mark.parametrize(
    "role",
    STANDARD_RUNTIME_ROLES,
)
async def test_runtime_pool_cannot_create_tables(
    runtime_pools,
    role,
):
    """Запрещает создание объектов обычным runtime."""
    pool = runtime_pools[role]

    async with pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await session.execute(
                    text(
                        """
                        CREATE TABLE public.unauthorized_table (
                            id INTEGER
                        )
                        """
                    )
                )

    assert exc.value.orig.sqlstate == "42501"


@pytest.mark.parametrize(
    "role",
    [
        PostgresRuntimeRole.API,
        PostgresRuntimeRole.EXECUTION,
    ],
)
async def test_runtime_pool_has_no_unscoped_research_access(
    runtime_pools,
    role,
):
    """Запрещает чтение исследований без tenant context."""
    pool = runtime_pools[role]

    async with pool.session_factory() as session, session.begin():
        result = await session.execute(
            text(
                """
                    SELECT COUNT(*)
                    FROM public.ai_research_runs
                    """
            )
        )

        assert result.scalar_one() == 0


@pytest_asyncio.fixture
async def runtime_research_rows(runtime_database):
    """Сохраняет полноценные исследования для security-тестов."""
    database, _ = runtime_database

    config = postgres_config()

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=config["user"],
        password=config["password"],
        host=config["host"],
        port=config["port"],
        database=database,
    )

    engine = create_async_engine(
        url,
        pool_size=1,
        max_overflow=0,
        echo=False,
    )

    try:
        factory = async_sessionmaker(
            engine,
            expire_on_commit=False,
            autoflush=False,
        )

        uow_factory = PostgresUnitOfWorkFactory(
            factory,
            statement_timeout_ms=2000,
            lock_timeout_ms=500,
            retention_days=30,
        )

        runs = []

        for tenant_id, user_id in (
            (125, 408),
            (125, 409),
            (126, 408),
        ):
            run = build_research(
                tenant_id=tenant_id,
                user_id=user_id,
            )

            await persist_research(
                uow_factory,
                run,
            )

            runs.append(run)

        return tuple(runs)

    finally:
        await engine.dispose()


def build_backend_context(
    tenant_id,
    user_id,
):
    """Создаёт тестовый контекст Backend Service."""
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


async def test_secure_uow_uses_real_runtime_pool(
    runtime_pools,
    runtime_research_rows,
):
    """Проверяет настоящий Secure UoW под ролью ai_api."""
    first, _, _ = runtime_research_rows

    api_pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        session_factory=api_pool.session_factory,
    )

    async with factory(
        security_context=build_backend_context(
            125,
            408,
        ),
    ) as uow:
        run = await uow.research.get(
            run_id=first.run_id,
            identity=first.identity,
        )

        assert run == first


@pytest.mark.parametrize(
    "foreign_index",
    [1, 2],
)
async def test_real_api_pool_blocks_foreign_research(
    runtime_pools,
    runtime_research_rows,
    foreign_index,
):
    """Скрывает чужие исследования под реальными credentials."""
    foreign_run = runtime_research_rows[foreign_index]

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    async with factory(
        security_context=build_backend_context(
            125,
            408,
        ),
    ) as uow:
        result = await uow.research.get(
            run_id=foreign_run.run_id,
            identity=foreign_run.identity,
        )

        assert result is None


async def test_real_runtime_pool_does_not_leak_context(
    runtime_pools,
    runtime_research_rows,
):
    """Проверяет очистку контекста настоящего runtime-пула."""
    first, second, third = runtime_research_rows

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    for expected in (first, second, third):
        async with factory(
            security_context=build_backend_context(
                expected.tenant_id,
                expected.user_id,
            ),
        ) as uow:
            run = await uow.research.get(
                run_id=expected.run_id,
                identity=expected.identity,
            )

            assert run == expected

            await uow.commit()

        async with pool.session_factory() as session, session.begin():
            result = await session.execute(
                text(
                    """
                        SELECT
                            ai_security.current_tenant_id(),
                            ai_security.current_user_id()
                        """
                )
            )

            assert tuple(result.one()) == (
                None,
                None,
            )

            result = await session.execute(
                text(
                    """
                        SELECT COUNT(*)
                        FROM ai_research_runs
                        """
                )
            )

            assert result.scalar_one() == 0


@pytest.mark.parametrize(
    "role",
    [
        PostgresRuntimeRole.EXECUTION,
        PostgresRuntimeRole.MAINTENANCE,
    ],
)
async def test_secure_uow_rejects_foreign_runtime_pool(
    runtime_pools,
    role,
):
    """Запрещает Public API использовать привилегии другого процесса."""
    from src.infrastructure.postgres.security_context import (
        DatabaseSecurityContextError,
    )

    pool = runtime_pools[role]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    with pytest.raises(
        DatabaseSecurityContextError,
        match="Unexpected database runtime role",
    ):
        async with factory(
            security_context=build_backend_context(
                125,
                408,
            ),
        ):
            pytest.fail("Foreign runtime pool must be rejected")


async def test_runtime_pool_rejects_bypass_rls(
    runtime_database,
):
    """Запрещает запуск пула с привилегией BYPASSRLS."""
    database, passwords = runtime_database

    admin = await connect_database(database)

    pool = PostgresRuntimePool(
        PostgresRuntimePoolConfig(
            url=build_runtime_url(
                database,
                PostgresRuntimeRole.API,
                passwords[PostgresRuntimeRole.API],
            ),
            role=PostgresRuntimeRole.API,
            pool_size=1,
            max_overflow=0,
        )
    )

    try:
        await admin.execute("ALTER ROLE ai_api BYPASSRLS")

        with pytest.raises(
            PostgresRuntimeRoleError,
            match="Unsafe PostgreSQL runtime privileges",
        ):
            await pool.start()

        assert not pool.initialized

    finally:
        try:
            await pool.stop()

            await admin.execute("ALTER ROLE ai_api NOBYPASSRLS")

        finally:
            await admin.close()


async def test_runtime_pool_lifecycle(
    runtime_pools,
):
    """Проверяет повторный запуск и освобождение ресурсов."""
    pool = runtime_pools[PostgresRuntimeRole.API]

    assert pool.initialized

    with pytest.raises(
        PostgresRuntimePoolError,
        match="PostgreSQL runtime pool is already initialized",
    ):
        await pool.start()

    await pool.stop()

    assert not pool.initialized

    with pytest.raises(PostgresRuntimePoolError):
        _ = pool.session_factory

    await pool.start()

    assert pool.initialized

    async with pool.session_factory() as session:
        result = await session.execute(text("SELECT 1"))

        assert result.scalar_one() == 1


async def test_research_idempotency_constraint_exists(
    runtime_database,
):
    """Проверяет имя ограничения ключа идемпотентности."""
    database, _ = runtime_database

    connection = await connect_database(database)

    try:
        constraint = await connection.fetchval(
            """
            SELECT conname
            FROM pg_constraint
            WHERE conrelid =
                'public.ai_research_runs'::regclass
              AND contype = 'u'
              AND conname =
                'uq_ai_research_runs_tenant_id'
            """
        )

        assert constraint == ("uq_ai_research_runs_tenant_id")

    finally:
        await connection.close()


async def test_runtime_repository_detects_duplicate_request(
    runtime_pools,
    runtime_research_rows,
):
    """Преобразует реальный PostgreSQL Unique Violation."""
    first, _, _ = runtime_research_rows

    duplicate = replace(
        first,
        run_id=uuid4(),
    )

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    with pytest.raises(
        ResearchDuplicateRequestError,
        match="Research request already exists",
    ):
        async with factory(
            security_context=build_backend_context(
                first.tenant_id,
                first.user_id,
            ),
        ) as uow:
            await uow.research.create(
                duplicate,
            )

            await uow.commit()


async def test_runtime_repository_detects_hidden_request_conflict(
    runtime_pools,
    runtime_research_rows,
):
    """Обнаруживает конфликт ключа скрытого исследования."""
    first, second, _ = runtime_research_rows

    duplicate_request = replace(
        second.request,
        request_id=first.request_id,
    )

    duplicate = replace(
        second,
        run_id=uuid4(),
        request=duplicate_request,
    )

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    context = build_backend_context(
        second.tenant_id,
        second.user_id,
    )

    with pytest.raises(
        ResearchDuplicateRequestError,
    ):
        async with factory(
            security_context=context,
        ) as uow:
            existing = await uow.research.find_by_request_id(
                tenant_id=second.tenant_id,
                request_id=first.request_id,
            )

            assert existing is None

            await uow.research.create(duplicate)

            await uow.commit()

    # После rollback создаётся новая транзакция.
    async with factory(
        security_context=context,
    ) as uow:
        existing = await uow.research.find_by_request_id(
            tenant_id=second.tenant_id,
            request_id=first.request_id,
        )

        assert existing is None


async def test_runtime_repository_does_not_mask_primary_key_conflict(
    runtime_pools,
    runtime_research_rows,
):
    """Не преобразует конфликт Primary Key в ошибку идемпотентности."""
    first, _, _ = runtime_research_rows

    duplicate_request = replace(
        first.request,
        request_id=uuid4(),
    )

    duplicate = replace(
        first,
        request=duplicate_request,
    )

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    with pytest.raises(IntegrityError):
        async with factory(
            security_context=build_backend_context(
                first.tenant_id,
                first.user_id,
            ),
        ) as uow:
            await uow.research.create(
                duplicate,
            )

            await uow.commit()


async def read_capacity_counters(
    database,
    tenant_id,
):
    """Получает фактические tenant и shard counters."""
    connection = await connect_database(database)

    try:
        row = await connection.fetchrow(
            """
            SELECT
                tenant.pending_runs AS tenant_pending,
                tenant.active_runs AS tenant_active,
                shard.pending_runs AS shard_pending,
                shard.active_runs AS shard_active
            FROM public.ai_tenant_capacity AS tenant
            JOIN public.ai_capacity_shard AS shard
                ON shard.shard_id = tenant.shard_id
            WHERE tenant.tenant_id = $1
            """,
            tenant_id,
        )

        assert row is not None

        return tuple(row)

    finally:
        await connection.close()


async def test_duplicate_request_rolls_back_capacity_reservation(
    runtime_database,
    runtime_pools,
    runtime_research_rows,
):
    """Откатывает резервирование capacity при конфликте Run."""
    from tests.helpers.research import TENANT_LIMITS

    database, _ = runtime_database

    first, _, _ = runtime_research_rows

    duplicate = replace(
        first,
        run_id=uuid4(),
    )

    before = await read_capacity_counters(
        database,
        first.tenant_id,
    )

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    with pytest.raises(
        ResearchDuplicateRequestError,
    ):
        async with factory(
            security_context=build_backend_context(
                first.tenant_id,
                first.user_id,
            ),
        ) as uow:
            await uow.capacity.lock_admission(
                tenant_id=first.tenant_id,
            )

            await uow.capacity.reserve(
                tenant_id=first.tenant_id,
                limits=TENANT_LIMITS,
            )

            await uow.research.create(
                duplicate,
            )

            await uow.commit()

    after = await read_capacity_counters(
        database,
        first.tenant_id,
    )

    assert after == before


def build_secure_start_service(
    runtime_pools,
):
    """Создаёт настоящий защищённый Admission Service."""
    pool = runtime_pools[PostgresRuntimeRole.API]

    return SecureStartResearchService(
        unit_of_work_factory=(
            SecureApplicationPostgresUnitOfWorkFactory(
                pool.session_factory,
            )
        ),
        limits_policy=create_limits_policy(settings),
        config=StartResearchConfig(
            tenant_limits=TENANT_LIMITS,
        ),
    )


def build_start_request(
    *,
    tenant_id=125,
    user_id=408,
    request_id=None,
    query="Analyze Spotify reviews",
):
    """Создаёт валидный запрос исследования."""
    return StartResearchDTO(
        request_id=request_id or uuid4(),
        identity=ResearchIdentity(
            tenant_id=tenant_id,
            user_id=user_id,
        ),
        query=query,
        limits=ResearchLimits(
            max_cost_usd=Decimal("0.05"),
            max_tool_calls=20,
            max_total_tokens=50_000,
            deadline_seconds=120,
        ),
    )


async def test_secure_start_research_creates_run(
    runtime_pools,
    runtime_database,
):
    """Принимает исследование под настоящей ролью ai_api."""
    service = build_secure_start_service(
        runtime_pools,
    )

    request = build_start_request()

    result = await service.execute(
        request,
        security_context=build_backend_context(
            125,
            408,
        ),
    )

    assert result.status == ResearchStatus.ACCEPTED

    database, _ = runtime_database

    counters = await read_capacity_counters(
        database,
        125,
    )

    assert counters[0] == 1
    assert counters[1] == 0

    connection = await connect_database(database)

    try:
        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM ai_run_events
            WHERE run_id = $1
            """,
            result.run_id,
        )

        assert count == 1

    finally:
        await connection.close()


async def test_secure_start_research_is_idempotent(
    runtime_pools,
    runtime_database,
):
    """Не резервирует capacity повторно."""
    service = build_secure_start_service(
        runtime_pools,
    )

    request = build_start_request()

    context = build_backend_context(
        125,
        408,
    )

    first = await service.execute(
        request,
        security_context=context,
    )

    second = await service.execute(
        request,
        security_context=context,
    )

    assert first.run_id == second.run_id

    database, _ = runtime_database

    counters = await read_capacity_counters(
        database,
        125,
    )

    assert counters[0] == 1


async def test_secure_start_hides_foreign_request(
    runtime_pools,
    runtime_database,
):
    """Не раскрывает чужое исследование внутри tenant."""
    service = build_secure_start_service(
        runtime_pools,
    )

    first_request = build_start_request()

    await service.execute(
        first_request,
        security_context=build_backend_context(
            125,
            408,
        ),
    )

    database, _ = runtime_database

    before = await read_capacity_counters(
        database,
        125,
    )

    foreign_request = build_start_request(
        user_id=409,
        request_id=first_request.request_id,
    )

    with pytest.raises(ResearchNotFoundError):
        await service.execute(
            foreign_request,
            security_context=build_backend_context(
                125,
                409,
            ),
        )

    after = await read_capacity_counters(
        database,
        125,
    )

    assert after == before


async def test_secure_start_isolates_tenant_request_ids(
    runtime_pools,
):
    """Разрешает независимые ключи разных tenant."""
    service = build_secure_start_service(
        runtime_pools,
    )

    first_request = build_start_request()

    second_request = build_start_request(
        tenant_id=126,
        request_id=first_request.request_id,
    )

    first = await service.execute(
        first_request,
        security_context=build_backend_context(
            125,
            408,
        ),
    )

    second = await service.execute(
        second_request,
        security_context=build_backend_context(
            126,
            408,
        ),
    )

    assert first.run_id != second.run_id


async def test_concurrent_secure_start_research(
    runtime_pools,
    runtime_database,
):
    """Создаёт единственное исследование при конкурентных повторах."""
    service = build_secure_start_service(
        runtime_pools,
    )

    request = build_start_request()

    context = build_backend_context(
        125,
        408,
    )

    responses = await asyncio.gather(
        *(
            service.execute(
                request,
                security_context=context,
            )
            for _ in range(10)
        )
    )

    assert len({response.run_id for response in responses}) == 1

    database, _ = runtime_database

    counters = await read_capacity_counters(
        database,
        125,
    )

    assert counters[0] == 1


async def test_api_can_lock_owned_research(
    runtime_pools,
    runtime_research_rows,
):
    """Блокирует собственный Run без UPDATE-привилегий Lease."""
    first, _, _ = runtime_research_rows

    pool = runtime_pools[PostgresRuntimeRole.API]

    factory = SecureApplicationPostgresUnitOfWorkFactory(
        pool.session_factory,
    )

    async with factory(
        security_context=build_backend_context(
            first.tenant_id,
            first.user_id,
        ),
    ) as uow:
        run = await uow.research.get_for_update(
            run_id=first.run_id,
            identity=first.identity,
        )

        assert run == first


async def test_runtime_pool_rejects_missing_rls(
    runtime_database,
):
    """Запрещает запуск пула при отключённой защите таблицы."""
    database, passwords = runtime_database

    connection = await connect_database(database)

    role = PostgresRuntimeRole.API

    pool = PostgresRuntimePool(
        PostgresRuntimePoolConfig(
            url=build_runtime_url(
                database,
                role,
                passwords[role],
            ),
            role=role,
            pool_size=1,
            max_overflow=0,
        )
    )

    try:
        await connection.execute(
            """
            ALTER TABLE ai_run_events
            DISABLE ROW LEVEL SECURITY
            """
        )

        with pytest.raises(
            PostgresRuntimeRoleError,
            match="Required PostgreSQL RLS protection is missing",
        ):
            await pool.start()

        assert not pool.initialized

    finally:
        await pool.stop()

        await connection.execute(
            """
            ALTER TABLE ai_run_events
            ENABLE ROW LEVEL SECURITY
            """
        )

        await connection.close()
