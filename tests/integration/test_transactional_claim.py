import asyncio
import os
from secrets import token_hex
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import URL, String, func, literal_column, select, text
from sqlalchemy.exc import DBAPIError

from src.application.schemas.claim_research import (
    ClaimResearchDTO,
)
from src.application.services.claim_request_hash import (
    calculate_claim_request_hash,
)
from src.domain.research.claim_errors import (
    ClaimIdempotencyConflictError,
    ClaimLeaseLostError,
)
from src.domain.research.scheduling import (
    SchedulerPolicy,
)
from src.infrastructure.postgres.adapters.transactional_claim import (
    TransactionalClaimAdapter,
)
from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
    PostgresRuntimePoolConfig,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
    PostgresRuntimeRoleError,
)
from tests.helpers.postgres_migrations import (
    connect_database,
    postgres_config,
    run_alembic,
)
from tests.helpers.postgres_security import (
    configure_claim_security,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_CLAIM_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def claim_database(
    migration_database,
):
    """Создаёт изолированную защищённую Claim database."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    admin = await connect_database(
        migration_database,
    )

    password = token_hex(32)

    password_configured = False

    try:
        await configure_claim_security(admin)

        statement = await admin.fetchval(
            """
            SELECT format(
                'ALTER ROLE ai_claim PASSWORD %L',
                $1::TEXT
            )
            """,
            password,
        )

        await admin.execute(statement)

        password_configured = True

        yield migration_database, admin, password

    finally:
        try:
            # Завершаем аварийную транзакцию,
            # если предыдущая операция завершилась ошибкой.
            if admin.is_in_transaction():
                await admin.execute("ROLLBACK")

            # Сбрасываем пароль только в том случае,
            # если он действительно был установлен.
            if password_configured:
                await admin.execute("ALTER ROLE ai_claim PASSWORD NULL")

        finally:
            await admin.close()


@pytest_asyncio.fixture
async def claim_pool(claim_database):
    """Создаёт настоящий пул ограниченной роли Claim."""
    database, _, password = claim_database

    config = postgres_config()

    postgres = PostgresRuntimePool(
        PostgresRuntimePoolConfig(
            url=URL.create(
                drivername="postgresql+asyncpg",
                username="ai_claim",
                password=password,
                host=config["host"],
                port=config["port"],
                database=database,
            ),
            role=PostgresRuntimeRole.CLAIM,
            pool_size=5,
            max_overflow=0,
        ),
    )

    try:
        await postgres.start()

        yield postgres

    finally:
        await postgres.stop()


@pytest.fixture
def claim_adapter(claim_pool):
    """Создаёт адаптер транзакционного назначения."""
    return TransactionalClaimAdapter(
        session_factory=claim_pool.session_factory,
        scheduler_policy=SchedulerPolicy(),
        lease_seconds=60,
    )


def build_claim(
    *,
    worker_id="worker-01",
    max_n=10,
    claim_request_id=None,
):
    """Создаёт тестовую команду Claim."""
    return ClaimResearchDTO(
        worker_id=worker_id,
        claim_request_id=claim_request_id or uuid4(),
        max_n=max_n,
        wait_ms=0,
    )


async def execute_claim(
    adapter,
    request,
    *,
    finalize_empty=True,
):
    """Выполняет Claim с каноническим request hash."""
    return await adapter.claim_batch(
        request=request,
        request_hash=calculate_claim_request_hash(
            request,
        ),
        finalize_empty=finalize_empty,
    )


async def test_transactional_claim_creates_assignment(
    claim_database,
    claim_adapter,
):
    """Атомарно назначает исследование Worker."""
    _, connection, _ = claim_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    request = build_claim()

    result = await execute_claim(
        claim_adapter,
        request,
    )

    assert result.finalized

    assert not result.no_work

    assert len(result.assignments) == 1

    assert len(result.execution_contexts) == 1

    assignment = result.assignments[0]

    context = result.execution_contexts[0]

    assert assignment.run_id == run_id

    assert assignment.worker_id == "worker-01"

    assert assignment.attempt == 1

    assert assignment.fence == 1

    assert assignment.lease_until <= assignment.deadline_at

    assert context.run_id == run_id

    assert context.query

    run = await connection.fetchrow(
        """
        SELECT status, attempt, fence, event_seq
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert run["status"] == "running"

    assert run["attempt"] == 1

    assert run["fence"] == 1

    lease = await connection.fetchrow(
        """
        SELECT worker_id, fence, lease_until
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert lease["worker_id"] == request.worker_id

    assert lease["fence"] == 1

    tenant = await connection.fetchrow(
        """
        SELECT pending_runs, active_runs
        FROM ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    assert tuple(tenant) == (0, 1)

    event = await connection.fetchrow(
        """
        SELECT type, seq
        FROM ai_run_events
        WHERE run_id = $1
        ORDER BY seq DESC
        LIMIT 1
        """,
        run_id,
    )

    assert event["type"] == "run_started"

    assert event["seq"] == run["event_seq"]

    receipt = await connection.fetchrow(
        """
        SELECT response, completed_at
        FROM ai_execution_commands
        WHERE command_id = $1
        """,
        request.claim_request_id,
    )

    assert receipt["response"] is not None

    assert receipt["completed_at"] is not None


async def test_transactional_claim_replays_assignment(
    claim_database,
    claim_adapter,
):
    """Не выполняет повторный Claim той же команды."""
    _, connection, _ = claim_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    request = build_claim()

    first = await execute_claim(
        claim_adapter,
        request,
    )

    second = await execute_claim(
        claim_adapter,
        request,
    )

    assert first.assignments == second.assignments

    assert first.execution_contexts == second.execution_contexts

    count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_leases
        """
    )

    assert count == 1


async def test_transactional_claim_rejects_changed_request(
    claim_database,
    claim_adapter,
):
    """Запрещает повтор команды с изменёнными параметрами."""
    _, connection, _ = claim_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    request = build_claim(
        max_n=1,
    )

    await execute_claim(
        claim_adapter,
        request,
    )

    changed = build_claim(
        claim_request_id=request.claim_request_id,
        max_n=2,
    )

    with pytest.raises(
        ClaimIdempotencyConflictError,
    ):
        await execute_claim(
            claim_adapter,
            changed,
        )


async def test_empty_claim_receipt_is_finalized(
    claim_database,
    claim_adapter,
):
    """Не выдаёт новую работу повтору пустой команды."""
    _, connection, _ = claim_database

    request = build_claim()

    first = await execute_claim(
        claim_adapter,
        request,
    )

    assert first.no_work

    assert first.finalized

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    replay = await execute_claim(
        claim_adapter,
        request,
    )

    assert replay.no_work

    assert replay.finalized

    new_request = build_claim()

    result = await execute_claim(
        claim_adapter,
        new_request,
    )

    assert len(result.assignments) == 1


async def test_intermediate_empty_claim_has_no_receipt(
    claim_database,
    claim_adapter,
):
    """Откатывает промежуточный пустой Claim."""
    _, connection, _ = claim_database

    request = build_claim()

    result = await execute_claim(
        claim_adapter,
        request,
        finalize_empty=False,
    )

    assert result.no_work

    assert not result.finalized

    count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_execution_commands
        WHERE command_id = $1
        """,
        request.claim_request_id,
    )

    assert count == 0


async def test_claim_replay_rejects_expired_lease(
    claim_database,
    claim_adapter,
):
    """Не восстанавливает назначение с истёкшей Lease."""
    _, connection, _ = claim_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    request = build_claim()

    await execute_claim(
        claim_adapter,
        request,
    )

    await connection.execute(
        """
        UPDATE ai_run_leases
        SET
            heartbeat_at =
                statement_timestamp() - interval '120 seconds',

            lease_until =
                statement_timestamp() - interval '60 seconds'

        WHERE run_id = $1
        """,
        run_id,
    )

    with pytest.raises(
        ClaimLeaseLostError,
    ):
        await execute_claim(
            claim_adapter,
            request,
        )


async def test_concurrent_claim_does_not_duplicate_run(
    claim_database,
    claim_adapter,
):
    """Не назначает одно исследование нескольким Worker."""
    _, connection, _ = claim_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    requests = [
        build_claim(
            worker_id=f"worker-{index}",
            max_n=1,
        )
        for index in range(5)
    ]

    responses = await asyncio.gather(
        *(
            execute_claim(
                claim_adapter,
                request,
            )
            for request in requests
        )
    )

    assignments = [
        assignment for response in responses for assignment in response.assignments
    ]

    assert len(assignments) == 1

    assert assignments[0].run_id == run_id

    count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert count == 1


async def test_concurrent_same_claim_command(
    claim_database,
    claim_adapter,
):
    """Сериализует одинаковые команды через durable receipt."""
    _, connection, _ = claim_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    request = build_claim()

    first, second = await asyncio.gather(
        execute_claim(
            claim_adapter,
            request,
        ),
        execute_claim(
            claim_adapter,
            request,
        ),
    )

    assert first.assignments == second.assignments

    assert len(first.assignments) == 1

    count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_execution_commands
        WHERE command_id = $1
        """,
        request.claim_request_id,
    )

    assert count == 1


async def test_claim_skips_locked_shard(
    claim_database,
    claim_adapter,
):
    """Выбирает другой shard при занятой блокировке."""
    database, connection, _ = claim_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    expected = await seed_tenant(
        connection,
        tenant_id=126,
    )

    blocker = await connect_database(
        database,
    )

    try:
        async with blocker.transaction():
            await blocker.execute(
                """
                SELECT shard_id
                FROM ai_capacity_shard
                WHERE shard_id = 5
                FOR UPDATE
                """
            )

            result = await execute_claim(
                claim_adapter,
                build_claim(),
            )

            assert len(result.assignments) == 1

            assert result.assignments[0].run_id == expected

    finally:
        await blocker.close()


async def test_claim_batch_assigns_multiple_researches(
    claim_database,
    claim_adapter,
):
    """Назначает несколько исследований одного shard."""
    _, connection, _ = claim_database

    expected = set()

    for tenant_id in (
        125,
        133,
        141,
        149,
    ):
        run_id = await seed_tenant(
            connection,
            tenant_id=tenant_id,
        )

        expected.add(run_id)

    result = await execute_claim(
        claim_adapter,
        build_claim(max_n=4),
    )

    assert {assignment.run_id for assignment in result.assignments} == expected

    assert len(result.execution_contexts) == 4

    shard = await connection.fetchrow(
        """
        SELECT pending_runs, active_runs
        FROM ai_capacity_shard
        WHERE shard_id = 5
        """
    )

    assert tuple(shard) == (0, 4)


async def test_claim_respects_requested_batch_size(
    claim_database,
    claim_adapter,
):
    """Не превышает число запрошенных назначений."""
    _, connection, _ = claim_database

    for tenant_id in (
        125,
        133,
        141,
    ):
        await seed_tenant(
            connection,
            tenant_id=tenant_id,
        )

    result = await execute_claim(
        claim_adapter,
        build_claim(max_n=2),
    )

    assert len(result.assignments) == 2

    remaining = await connection.fetchval(
        """
        SELECT pending_runs
        FROM ai_capacity_shard
        WHERE shard_id = 5
        """
    )

    assert remaining == 1


async def test_claim_rolls_back_when_event_creation_fails(
    claim_database,
    claim_adapter,
    monkeypatch,
):
    """Откатывает назначение при ошибке сохранения события."""
    from src.infrastructure.postgres.adapters import (
        transactional_claim,
    )

    _, connection, _ = claim_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    monkeypatch.setattr(
        transactional_claim,
        "CREATE_CLAIM_EVENT_SQL",
        text(
            """
            SELECT 1 / 0
            WHERE CAST(:run_id AS UUID) IS NOT NULL
              AND CAST(:event_seq AS BIGINT) > 0
              AND CAST(:attempt AS INTEGER) > 0
              AND CAST(:claimed_at AS TIMESTAMPTZ) IS NOT NULL
            """
        ),
    )

    request = build_claim()

    with pytest.raises(Exception):  # noqa: B017
        await execute_claim(
            claim_adapter,
            request,
        )

    run = await connection.fetchrow(
        """
        SELECT status, attempt, fence
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert tuple(run) == (
        "accepted",
        0,
        0,
    )

    lease_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert lease_count == 0

    receipt_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_execution_commands
        WHERE command_id = $1
        """,
        request.claim_request_id,
    )

    assert receipt_count == 0

    capacity = await connection.fetchrow(
        """
        SELECT
            pending_runs,
            active_runs,
            virtual_runtime
        FROM ai_tenant_capacity
        WHERE tenant_id = 125
        """
    )

    assert tuple(capacity) == (1, 0, 0)


async def test_claim_rolls_back_when_receipt_fails(
    claim_database,
    claim_adapter,
    monkeypatch,
):
    """Откатывает Run, Lease и Capacity при ошибке receipt."""
    from src.infrastructure.postgres.repositories.execution_command_repository import (
        ExecutionCommandRepository,
    )

    _, connection, _ = claim_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    async def fail_complete(*args, **kwargs):
        raise RuntimeError("Receipt write failed")

    monkeypatch.setattr(
        ExecutionCommandRepository,
        "complete",
        fail_complete,
    )

    with pytest.raises(
        RuntimeError,
        match="Receipt write failed",
    ):
        await execute_claim(
            claim_adapter,
            build_claim(),
        )

    status = await connection.fetchval(
        """
        SELECT status
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert status == "accepted"

    assert await connection.fetchval("SELECT COUNT(*) FROM ai_run_leases") == 0

    assert await connection.fetchval("SELECT COUNT(*) FROM ai_execution_commands") == 0


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM public.ai_llm_operations",
        "SELECT * FROM public.ai_run_results",
        "SELECT * FROM public.ai_run_evidence",
        "SELECT * FROM public.ai_run_metrics",
        """
        UPDATE public.ai_research_runs
        SET tenant_id = 999
        """,
        """
        UPDATE public.ai_research_runs
        SET budget_limit_usd = 100
        """,
        "DELETE FROM public.ai_research_runs",
        "DELETE FROM public.ai_execution_commands",
        "SET ROLE ai_schema_owner",
        "CREATE TABLE public.unsafe_table (id INTEGER)",
    ],
)
async def test_claim_rejects_forbidden_operations(
    claim_pool,
    statement,
):
    """Проверяет минимальные полномочия роли Claim."""
    async with claim_pool.session_factory() as session:
        with pytest.raises(DBAPIError) as exc:
            async with session.begin():
                await session.execute(
                    text(statement),
                )

    assert exc.value.orig.sqlstate == "42501"


async def test_claim_receipt_worker_isolation(
    claim_database,
    claim_adapter,
    claim_pool,
):
    """Не позволяет Worker читать receipt другого Worker."""
    _, connection, _ = claim_database

    await seed_tenant(
        connection,
        tenant_id=125,
    )

    request = build_claim(
        worker_id="worker-01",
    )

    await execute_claim(
        claim_adapter,
        request,
    )

    async with claim_pool.session_factory() as session, session.begin():
        await session.execute(
            text(
                """
                    SELECT set_config(
                        'app.worker_id',
                        'worker-02',
                        true
                    )
                    """
            )
        )

        count = await session.scalar(
            text(
                """
                    SELECT COUNT(*)
                    FROM ai_execution_commands
                    WHERE command_id = :command_id
                    """
            ),
            {
                "command_id": request.claim_request_id,
            },
        )

        assert count == 0


async def test_execution_commands_security_ownership(
    claim_database,
):
    """Проверяет владельца и обязательную RLS-защиту таблицы."""
    _, connection, _ = claim_database

    row = await connection.fetchrow(
        """
        SELECT
            pg_get_userbyid(relation.relowner) AS owner,

            relation.relrowsecurity AS rls_enabled,

            relation.relforcerowsecurity AS rls_forced

        FROM pg_catalog.pg_class AS relation

        JOIN pg_catalog.pg_namespace AS namespace
            ON namespace.oid = relation.relnamespace

        WHERE namespace.nspname = 'public'

          AND relation.relname = 'ai_execution_commands'
        """
    )

    assert row is not None

    assert row["owner"] == "ai_schema_owner"

    assert row["rls_enabled"] is True

    assert row["rls_forced"] is True


async def test_claim_pool_uses_real_database_identity(
    claim_pool,
):
    """Проверяет реальную PostgreSQL identity Claim Pool."""
    async with claim_pool.session_factory() as session, session.begin():
        result = await session.execute(
            select(
                literal_column(
                    "session_user",
                    type_=String(),
                ),
                literal_column(
                    "current_user",
                    type_=String(),
                ),
                func.current_setting("row_security"),
            )
        )

        assert tuple(result.one()) == (
            "ai_claim",
            "ai_claim",
            "on",
        )


async def test_claim_pool_can_restart(
    claim_pool,
):
    """Проверяет повторную инициализацию Claim Pool."""
    await claim_pool.stop()

    await claim_pool.start()

    async with claim_pool.session_factory() as session:
        result = await session.execute(
            select(
                literal_column(
                    "current_user",
                    type_=String(),
                )
            )
        )

        assert result.scalar_one() == "ai_claim"


async def test_claim_pool_rejects_missing_registry_rls(
    claim_database,
    claim_pool,
):
    """Запрещает запуск Claim Pool без FORCE RLS."""
    _, connection, _ = claim_database

    await claim_pool.stop()

    await connection.execute(
        """
        ALTER TABLE public.ai_execution_commands
        NO FORCE ROW LEVEL SECURITY
        """
    )

    try:
        with pytest.raises(
            PostgresRuntimeRoleError,
            match="Claim Registry security is missing",
        ):
            await claim_pool.start()

    finally:
        await claim_pool.stop()

        await connection.execute(
            """
            ALTER TABLE public.ai_execution_commands
            FORCE ROW LEVEL SECURITY
            """
        )
