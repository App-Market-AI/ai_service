import asyncio
import os
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from src.domain.research.capacity import (
    CapacityLimitError,
    CapacityLimits,
    CapacityOperation,
)
from src.infrastructure.postgres.repositories.capacity import (
    CapacityRepository,
)
from tests.helpers.postgres_migrations import (
    D03_REVISION,
    connect_database,
    insert_run,
    run_alembic,
)
from tests.helpers.shard_capacity import (
    configure_capacity_limits,
)

# from tests.helpers.c import run_alembic

D02_REVISION = "848e0a151030"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_CAPACITY_TESTS") != "1",
        reason="Capacity tests require isolated PostgreSQL",
    ),
]


TENANT_LIMITS = CapacityLimits(
    max_active=5,
    max_pending_admission=20,
    max_outstanding=25,
)


@pytest_asyncio.fixture
async def session_factory(migration_database):
    """Создаёт Session Factory для отдельной тестовой БД."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    url = URL.create(
        drivername="postgresql+asyncpg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        database=migration_database,
    )

    engine = create_async_engine(
        url,
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        hide_parameters=True,
    )

    factory = async_sessionmaker(
        engine,
        expire_on_commit=False,
    )

    try:
        yield factory

    finally:
        await engine.dispose()


async def admit(
    session_factory,
    tenant_id: int,
) -> bool:
    """Резервирует pending slot в независимой транзакции."""
    try:
        async with session_factory() as session, session.begin():
            repository = CapacityRepository(
                session,
            )

            locked = await repository.lock_pair(
                tenant_id=tenant_id,
                initial_limits=TENANT_LIMITS,
            )

            await repository.apply(
                locked,
                CapacityOperation.ADMIT,
            )

        return True

    except CapacityLimitError:
        return False


async def get_counters(
    session_factory,
    tenant_id: int,
):
    """Возвращает глобальные и индивидуальные capacity counters."""
    async with session_factory() as session:
        global_result = await session.execute(
            text(
                """
                SELECT
                    COALESCE(SUM(pending_runs), 0)
                        AS pending_runs,
                    COALESCE(SUM(active_runs), 0)
                        AS active_runs
                FROM ai_capacity_shard
                """
            )
        )

        tenant_result = await session.execute(
            text(
                """
                SELECT
                    pending_runs,
                    active_runs
                FROM ai_tenant_capacity
                WHERE tenant_id = :tenant_id
                """
            ),
            {
                "tenant_id": tenant_id,
            },
        )

        return (
            global_result.one(),
            tenant_result.one(),
        )


async def apply_operation(
    session_factory,
    tenant_id: int,
    operation: CapacityOperation,
) -> None:
    """Выполняет изменение capacity в транзакции."""
    async with session_factory() as session, session.begin():
        repository = CapacityRepository(session)

        locked = await repository.lock_pair(
            tenant_id=tenant_id,
        )

        await repository.apply(
            locked,
            operation,
        )


async def test_first_admission(session_factory):
    """Проверяет создание tenant и резервирование слота."""
    assert await admit(
        session_factory,
        tenant_id=125,
    )

    global_row, tenant_row = await get_counters(
        session_factory,
        tenant_id=125,
    )

    assert global_row.pending_runs == 1
    assert tenant_row.pending_runs == 1

    assert global_row.active_runs == 0
    assert tenant_row.active_runs == 0


async def test_concurrent_tenant_admission(
    session_factory,
):
    """Проверяет устойчивость tenant limits к гонкам."""
    results = await asyncio.gather(
        *(
            admit(
                session_factory,
                tenant_id=125,
            )
            for _ in range(50)
        )
    )

    assert results.count(True) == 20

    assert results.count(False) == 30

    global_row, tenant_row = await get_counters(
        session_factory,
        tenant_id=125,
    )

    assert global_row.pending_runs == 20

    assert tenant_row.pending_runs == 20


async def test_concurrent_global_admission(
    session_factory,
):
    """Проверяет глобальный admission limit между шардами."""
    async with session_factory() as session, session.begin():
        await configure_capacity_limits(
            session,
            limits=CapacityLimits(
                max_active=8,
                max_pending_admission=16,
                max_outstanding=24,
            ),
        )

    results = await asyncio.wait_for(
        asyncio.gather(
            *(
                admit(
                    session_factory,
                    tenant_id=1000 + index,
                )
                for index in range(50)
            )
        ),
        timeout=15,
    )

    assert results.count(True) == 16

    assert results.count(False) == 34

    async with session_factory() as session:
        global_pending = await session.scalar(
            text(
                """
                SELECT COALESCE(SUM(pending_runs), 0)
                FROM ai_capacity_shard
                """
            )
        )

        total_tenant_pending = await session.scalar(
            text(
                """
                SELECT COALESCE(SUM(pending_runs), 0)
                FROM ai_tenant_capacity
                """
            )
        )

        shards = (
            await session.execute(
                text(
                    """
                    SELECT
                        shard_id,
                        pending_runs,
                        active_runs
                    FROM ai_capacity_shard
                    ORDER BY shard_id
                    """
                )
            )
        ).all()

    assert global_pending == 16

    assert total_tenant_pending == 16

    assert len(shards) == 8

    for shard in shards:
        assert shard.pending_runs == 2

        assert shard.active_runs == 0


async def test_tenant_capacity_is_independent(
    session_factory,
):
    """Проверяет независимость tenant admission limits."""
    first_results = await asyncio.gather(
        *(admit(session_factory, 125) for _ in range(25))
    )

    assert first_results.count(True) == 20

    second_results = await asyncio.gather(
        *(admit(session_factory, 126) for _ in range(10))
    )

    assert second_results.count(True) == 10

    global_row, first_tenant = await get_counters(
        session_factory,
        tenant_id=125,
    )

    _, second_tenant = await get_counters(
        session_factory,
        tenant_id=126,
    )

    assert global_row.pending_runs == 30

    assert first_tenant.pending_runs == 20

    assert second_tenant.pending_runs == 10


async def test_concurrent_claim_limit(
    session_factory,
):
    """Проверяет устойчивость active limit к гонкам."""
    await asyncio.gather(*(admit(session_factory, 125) for _ in range(20)))

    async def claim() -> bool:
        try:
            await apply_operation(
                session_factory,
                125,
                CapacityOperation.CLAIM,
            )

            return True

        except CapacityLimitError:
            return False

    results = await asyncio.gather(*(claim() for _ in range(10)))

    assert results.count(True) == 5
    assert results.count(False) == 5

    global_row, tenant_row = await get_counters(
        session_factory,
        tenant_id=125,
    )

    assert global_row.pending_runs == 15
    assert global_row.active_runs == 5

    assert tenant_row.pending_runs == 15
    assert tenant_row.active_runs == 5


async def test_requeue_above_admission_threshold(
    session_factory,
):
    """Проверяет возврат уже принятого Run в очередь."""
    # Создаём 20 pending Run.
    for _ in range(20):
        assert await admit(
            session_factory,
            125,
        )

    # Переводим пять Run в active.
    for _ in range(5):
        await apply_operation(
            session_factory,
            125,
            CapacityOperation.CLAIM,
        )

    # Снова заполняем pending до 20.
    for _ in range(5):
        assert await admit(
            session_factory,
            125,
        )

    # Теперь pending=20, active=5.
    await apply_operation(
        session_factory,
        125,
        CapacityOperation.REQUEUE,
    )

    global_row, tenant_row = await get_counters(
        session_factory,
        tenant_id=125,
    )

    assert tenant_row.pending_runs == 21
    assert tenant_row.active_runs == 4

    assert global_row.pending_runs == 21
    assert global_row.active_runs == 4

    # Новый Run принимать нельзя.
    assert not await admit(
        session_factory,
        125,
    )


async def test_capacity_rollback(session_factory):
    """Проверяет откат обеих capacity rows."""
    assert await admit(
        session_factory,
        tenant_id=125,
    )

    with pytest.raises(RuntimeError):
        async with session_factory() as session, session.begin():
            repository = CapacityRepository(
                session,
            )

            locked = await repository.lock_pair(
                tenant_id=125,
            )

            await repository.apply(
                locked,
                CapacityOperation.ADMIT,
            )

            # Имитируем ошибку после резервирования.
            raise RuntimeError("Synthetic failure")

    global_row, tenant_row = await get_counters(
        session_factory,
        tenant_id=125,
    )

    assert global_row.pending_runs == 1

    assert tenant_row.pending_runs == 1


async def test_capacity_cancellation_rolls_back(
    session_factory,
):
    """Проверяет освобождение блокировок при cancellation."""
    assert await admit(
        session_factory,
        tenant_id=125,
    )

    reserved = asyncio.Event()

    async def execute():
        async with session_factory() as session, session.begin():
            repository = CapacityRepository(
                session,
            )

            locked = await repository.lock_pair(
                tenant_id=125,
            )

            await repository.apply(
                locked,
                CapacityOperation.ADMIT,
            )

            reserved.set()

            await asyncio.Event().wait()

    task = asyncio.create_task(execute())

    try:
        await asyncio.wait_for(
            reserved.wait(),
            timeout=3,
        )

    finally:
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

    # Следующая транзакция должна получить блокировку.
    assert await asyncio.wait_for(
        admit(session_factory, 125),
        timeout=3,
    )

    global_row, tenant_row = await get_counters(
        session_factory,
        tenant_id=125,
    )

    # Initial admission + последний успешный admission.
    # Отменённая операция не должна учитываться.
    assert global_row.pending_runs == 2

    assert tenant_row.pending_runs == 2


async def test_repository_requires_transaction(
    session_factory,
):
    """Проверяет явную транзакционную границу."""
    async with session_factory() as session:
        repository = CapacityRepository(session)

        with pytest.raises(
            RuntimeError,
            match="active transaction",
        ):
            await repository.lock_pair(
                tenant_id=125,
                initial_limits=TENANT_LIMITS,
            )


@pytest.mark.parametrize(
    "assignments",
    [
        "pending_runs = -1",
        "active_runs = -1",
        "active_runs = 26",
        "pending_runs = 151",
        "max_active = 0",
        "max_pending_admission = 0",
        "max_outstanding = 0",
        "max_active = 151",
        "max_pending_admission = 151",
        "shard_id = -1",
    ],
)
async def test_shard_capacity_constraints(
    session_factory,
    assignments,
):
    """Проверяет ограничения отдельного capacity shard."""
    with pytest.raises(IntegrityError):
        async with session_factory() as session, session.begin():
            await session.execute(
                text(
                    f"""
                    UPDATE ai_capacity_shard
                    SET {assignments}
                    WHERE shard_id = 0
                    """
                )
            )


@pytest.mark.parametrize(
    "assignments",
    [
        "pending_runs = -1",
        "active_runs = -1",
        "active_runs = 6",
        "pending_runs = 26",
        "weight = 0",
        "weight = 11",
        "tenant_id = 0",
        "virtual_runtime = -1",
        "virtual_runtime = 'NaN'::numeric",
    ],
)
async def test_tenant_capacity_constraints(
    session_factory,
    assignments,
):
    """Проверяет ограничения отдельного tenant."""
    assert await admit(
        session_factory,
        tenant_id=125,
    )

    with pytest.raises(IntegrityError):
        async with session_factory() as session, session.begin():
            await session.execute(
                text(
                    f"""
                        UPDATE ai_tenant_capacity
                        SET {assignments}
                        WHERE tenant_id = 125
                        """
                )
            )


async def test_capacity_topology_initialized(
    session_factory,
):
    """Проверяет создание topology и восьми шардов."""
    async with session_factory() as session:
        topology = (
            await session.execute(
                text(
                    """
                    SELECT
                        singleton_id,
                        shard_count,
                        max_active,
                        max_pending_admission,
                        max_outstanding
                    FROM ai_capacity_topology
                    """
                )
            )
        ).one()

        counters = (
            await session.execute(
                text(
                    """
                    SELECT
                        COUNT(*) AS shard_count,
                        SUM(pending_runs) AS pending_runs,
                        SUM(active_runs) AS active_runs,
                        SUM(max_active) AS max_active,
                        SUM(max_pending_admission)
                            AS max_pending_admission,
                        SUM(max_outstanding)
                            AS max_outstanding
                    FROM ai_capacity_shard
                    """
                )
            )
        ).one()

    assert topology.singleton_id == 1

    assert topology.shard_count == 8

    assert topology.max_active == 200

    assert topology.max_pending_admission == 1000

    assert topology.max_outstanding == 1200

    assert counters.shard_count == 8

    assert counters.pending_runs == 0

    assert counters.active_runs == 0

    assert counters.max_active == topology.max_active

    assert counters.max_pending_admission == topology.max_pending_admission

    assert counters.max_outstanding == topology.max_outstanding


async def test_legacy_capacity_table_removed(
    session_factory,
):
    """Проверяет отсутствие устаревших capacity tables."""
    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT
                    to_regclass(
                        'public.ai_tenant_slots'
                    )::text AS tenant_slots,

                    to_regclass(
                        'public.ai_global_capacity'
                    )::text AS global_capacity
                """
            )
        )

        row = result.one()

    assert row.tenant_slots is None

    assert row.global_capacity is None


async def test_capacity_migration_backfill(
    migration_database,
):
    """Проверяет восстановление counters из ResearchRun."""
    await run_alembic(
        migration_database,
        "upgrade",
        D02_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        await insert_run(
            connection,
            tenant_id=125,
        )

        active_run_id = await insert_run(
            connection,
            tenant_id=125,
        )

        await insert_run(
            connection,
            tenant_id=126,
        )

        terminal_run_id = await insert_run(
            connection,
            tenant_id=126,
        )

        await connection.execute(
            """
            UPDATE ai_research_runs
            SET
                status = 'running',
                attempt = 1,
                fence = 1,
                worker_id = 'worker-01',
                started_at = now(),
                lease_until = LEAST(
                    deadline_at,
                    now() + interval '60 seconds'
                )
            WHERE run_id = $1
            """,
            active_run_id,
        )

        await connection.execute(
            """
            UPDATE ai_research_runs
            SET
                status = 'cancelled',
                cancel_requested = true,
                cancel_requested_at = now(),
                finished_at = now(),
                expires_at = now() + interval '30 days'
            WHERE run_id = $1
            """,
            terminal_run_id,
        )

    finally:
        await connection.close()

    # Применяем именно миграцию, выполняющую backfill.
    await run_alembic(
        migration_database,
        "upgrade",
        D03_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        global_row = await connection.fetchrow(
            """
            SELECT pending_runs, active_runs
            FROM ai_global_capacity
            WHERE singleton_id = 1
            """
        )

        tenant_rows = await connection.fetch(
            """
            SELECT
                tenant_id,
                pending_runs,
                active_runs
            FROM ai_tenant_capacity
            ORDER BY tenant_id
            """
        )

        assert global_row["pending_runs"] == 2

        assert global_row["active_runs"] == 1

        assert len(tenant_rows) == 2

        assert tenant_rows[0]["tenant_id"] == 125

        assert tenant_rows[0]["pending_runs"] == 1

        assert tenant_rows[0]["active_runs"] == 1

        assert tenant_rows[1]["tenant_id"] == 126

        assert tenant_rows[1]["pending_runs"] == 1

        assert tenant_rows[1]["active_runs"] == 0

    finally:
        await connection.close()


async def test_legacy_slots_require_identity_mapping(
    migration_database,
):
    """Проверяет защиту данных legacy capacity."""
    await run_alembic(
        migration_database,
        "upgrade",
        D02_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        tenant_id = uuid4()

        await connection.execute(
            """
            INSERT INTO ai_tenant_slots (
                tenant_id,
                active_runs,
                max_runs
            )
            VALUES ($1, 0, 5)
            """,
            tenant_id,
        )

        # Миграция должна отклонить перенос legacy tenant.
        result = await run_alembic(
            migration_database,
            "upgrade",
            D03_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert "Legacy tenant slots require explicit identity mapping" in result.stderr

        # Проверяем, что неуспешная миграция
        # не удалила существующую запись.
        saved = await connection.fetchval(
            """
            SELECT tenant_id
            FROM ai_tenant_slots
            WHERE tenant_id = $1
            """,
            tenant_id,
        )

        assert saved == tenant_id

        # Проверяем откат Alembic revision.
        current_revision = await connection.fetchval(
            """
            SELECT version_num
            FROM alembic_version
            """
        )

        assert current_revision == D02_REVISION

    finally:
        await connection.close()


async def test_capacity_downgrade_and_reupgrade(
    migration_database,
):
    """Проверяет безопасный rollback пустого registry."""

    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "downgrade",
        D02_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        old_table = await connection.fetchval(
            """
            SELECT to_regclass(
                'public.ai_tenant_slots'
            )::text
            """
        )

        assert old_table == "ai_tenant_slots"

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )


async def test_capacity_constraints_are_installed(
    session_factory,
):
    """Проверяет наличие всех capacity constraints."""
    expected = {
        "ai_capacity_topology": {
            "singleton_valid",
            "shard_count_valid",
            "limits_valid",
        },
        "ai_capacity_shard": {
            "shard_id_valid",
            "counters_non_negative",
            "limits_valid",
            "active_limit",
            "outstanding_limit",
        },
        "ai_tenant_capacity": {
            "tenant_positive",
            "counters_non_negative",
            "limits_valid",
            "active_limit",
            "outstanding_limit",
            "weight_valid",
            "virtual_runtime_valid",
        },
    }

    async with session_factory() as session:
        result = await session.execute(
            text(
                """
                SELECT
                    relation.relname AS table_name,
                    constraint_data.conname AS constraint_name,
                    constraint_data.convalidated AS validated

                FROM pg_constraint AS constraint_data

                JOIN pg_class AS relation
                    ON relation.oid = constraint_data.conrelid

                JOIN pg_namespace AS namespace
                    ON namespace.oid = relation.relnamespace

                WHERE constraint_data.contype = 'c'

                  AND namespace.nspname = 'public'

                  AND relation.relname IN (
                      'ai_capacity_topology',
                      'ai_capacity_shard',
                      'ai_tenant_capacity'
                  )
                """
            )
        )

        actual = {
            (row.table_name, row.constraint_name): row.validated for row in result
        }

    for table_name, constraint_names in expected.items():
        for constraint_name in constraint_names:
            full_name = f"ck_{table_name}_{constraint_name}"

            assert (table_name, full_name) in actual, f"Missing constraint: {full_name}"

            assert actual[(table_name, full_name)], (
                f"Constraint is not validated: {full_name}"
            )


@pytest.mark.parametrize(
    "assignments",
    [
        "singleton_id = 2",
        "shard_count = 0",
        "shard_count = 32769",
        "max_active = 0",
        "max_pending_admission = 0",
        "max_outstanding = 0",
        "max_active = 7",
        "max_active = 1201",
        "max_pending_admission = 1201",
    ],
)
async def test_capacity_topology_constraints(
    session_factory,
    assignments,
):
    """Проверяет ограничения постоянной capacity topology."""
    with pytest.raises(IntegrityError):
        async with session_factory() as session, session.begin():
            await session.execute(
                text(
                    f"""
                    UPDATE ai_capacity_topology
                    SET {assignments}
                    WHERE singleton_id = 1
                    """
                )
            )
