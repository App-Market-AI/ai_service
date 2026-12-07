import asyncio
import json
import os
from dataclasses import replace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.exc import DBAPIError

from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import FinalizationStatus
from src.domain.research.finalization_errors import (
    FinalizationIdempotencyConflictError,
)
from src.infrastructure.postgres.adapters.transactional_finalization import (
    TransactionalFinalizationAdapter,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import (
    build_claim,
    create_claim_adapter,
    execute_claim,
    open_execution_pool,
)
from tests.helpers.finalization import (
    build_complete,
    build_fail,
    open_finalization_session_factory,
    prepare_finalization_database,
    read_research_state,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_FINALIZATION_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def finalization_database(
    migration_database,
):
    """Создаёт временную защищённую БД."""
    async with prepare_finalization_database(
        migration_database,
    ) as (
        connection,
        claim_password,
        finalization_password,
    ):
        yield (
            migration_database,
            connection,
            claim_password,
            finalization_password,
        )


@pytest_asyncio.fixture
async def finalization_claim_pool(
    finalization_database,
):
    """Создаёт пул назначения исследований."""
    database, _, password, _ = finalization_database

    async with open_execution_pool(
        database=database,
        role=PostgresRuntimeRole.CLAIM,
        password=password,
    ) as postgres:
        yield postgres


@pytest_asyncio.fixture
async def finalization_session_factory(
    finalization_database,
):
    """Создаёт защищённую Session Factory."""
    database, _, _, password = finalization_database

    async with open_finalization_session_factory(
        database=database,
        password=password,
    ) as factory:
        yield factory


@pytest.fixture
def finalization_adapter(
    finalization_session_factory,
):
    """Создаёт настоящий транзакционный адаптер."""
    return TransactionalFinalizationAdapter(
        session_factory=finalization_session_factory,
        statement_timeout_ms=5000,
        lock_timeout_ms=2000,
    )


@pytest_asyncio.fixture
async def claimed_research(
    finalization_database,
    finalization_claim_pool,
):
    """Создаёт и назначает исследование через Claim."""
    _, connection, _, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=125,
    )

    adapter = create_claim_adapter(
        finalization_claim_pool,
    )

    response = await execute_claim(
        adapter,
        build_claim(
            worker_id="worker-01",
            max_n=1,
        ),
    )

    assert response.finalized

    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == run_id

    assert assignment.fence == 1

    return assignment


@pytest.fixture
def complete_request(
    claimed_research,
):
    """Создаёт команду для назначенного исследования."""
    assignment = claimed_research

    return build_complete(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        worker_id=assignment.worker_id,
        fence=assignment.fence,
    )


@pytest.fixture
def fail_request(
    claimed_research,
):
    """Создаёт команду завершения с ошибкой."""
    assignment = claimed_research

    return build_fail(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        worker_id=assignment.worker_id,
        fence=assignment.fence,
    )


async def test_complete_research(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Атомарно сохраняет результат и освобождает ресурсы."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["status"] == "running"

    assert before["lease"] is not None

    assert before["result"] is None

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.APPLIED

    assert response.run_status == ResearchStatus.SUCCEEDED

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "succeeded"

    assert after["run"]["result_kind"] == "full"

    assert after["run"]["error_code"] is None

    assert after["lease"] is None

    assert after["result"] is not None

    assert json.loads(
        after["result"]["answer"],
    ) == {
        "answer": "Research completed",
    }

    assert after["result"]["result_schema_version"] == 1

    assert after["result"]["warnings"] == [
        "PARTIAL_EVIDENCE",
    ]

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)

    assert after["tenant"]["pending_runs"] == (before["tenant"]["pending_runs"])

    assert after["shard"]["pending_runs"] == (before["shard"]["pending_runs"])

    assert after["run"]["event_seq"] == (before["run"]["event_seq"] + 1)

    assert len(after["events"]) == (len(before["events"]) + 1)

    assert after["events"][-1]["type"] == "run_finished"

    assert response.event_seq == after["run"]["event_seq"]

    assert response.finalized_at == (after["run"]["finished_at"])

    assert response.finalized_at == (after["result"]["finalized_at"])

    assert response.finalized_at == (after["events"][-1]["created_at"])


async def test_fail_research(
    finalization_database,
    finalization_adapter,
    fail_request,
):
    """Завершает исследование с ошибкой и освобождает ресурсы."""
    _, connection, _, _ = finalization_database

    run_id = fail_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    response = await finalization_adapter.fail(
        request=fail_request,
    )

    assert response.status == FinalizationStatus.APPLIED

    assert response.run_status == ResearchStatus.FAILED

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "failed"

    assert after["run"]["result_kind"] is None

    assert after["run"]["error_code"] == "internal_error"

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["result"]["answer"] is None

    assert after["result"]["result_schema_version"] is None

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)

    assert len(after["events"]) == (len(before["events"]) + 1)

    assert after["events"][-1]["type"] == "run_finished"


async def test_complete_research_is_idempotent(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Не повторяет изменения при повторе команды."""
    _, connection, _, _ = finalization_database

    first = await finalization_adapter.complete(
        request=complete_request,
    )

    first_state = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    second = await finalization_adapter.complete(
        request=complete_request,
    )

    second_state = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert first.status == FinalizationStatus.APPLIED

    assert second == first

    assert second_state == first_state


async def test_complete_persists_command_receipt(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Сохраняет durable результат команды финализации."""
    _, connection, _, _ = finalization_database

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    receipt = await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_execution_commands
        WHERE command_type = 'research_finalization'
          AND caller_id = $1
          AND command_id = $2
        """,
        complete_request.context.worker_id,
        complete_request.context.finalization_request_id,
    )

    assert receipt is not None

    assert receipt["completed_at"] is not None

    assert len(receipt["request_hash"]) == 32

    saved_response = json.loads(
        receipt["response"],
    )

    assert saved_response["status"] == "applied"

    assert saved_response["run_status"] == "succeeded"

    assert saved_response["event_seq"] == response.event_seq

    assert saved_response["run_id"] == str(
        complete_request.context.run_id,
    )


async def test_complete_rejects_changed_payload(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Запрещает изменение содержимого завершённой команды."""
    _, connection, _, _ = finalization_database

    await finalization_adapter.complete(
        request=complete_request,
    )

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    changed_request = replace(
        complete_request,
        result_json='{"answer":"Different answer"}',
    )

    with pytest.raises(
        FinalizationIdempotencyConflictError,
    ):
        await finalization_adapter.complete(
            request=changed_request,
        )

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after == before


async def test_finalization_rejects_changed_operation(
    finalization_adapter,
    complete_request,
    fail_request,
):
    """Запрещает менять тип идемпотентной команды."""
    await finalization_adapter.complete(
        request=complete_request,
    )

    changed_request = replace(
        fail_request,
        context=complete_request.context,
    )

    with pytest.raises(
        FinalizationIdempotencyConflictError,
    ):
        await finalization_adapter.fail(
            request=changed_request,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("worker_id", "foreign-worker"),
        ("tenant_id", 999999),
        ("fence", 999),
        ("run_id", uuid4()),
    ],
)
async def test_finalization_rejects_invalid_ownership(
    finalization_database,
    finalization_adapter,
    complete_request,
    field,
    value,
):
    """Отклоняет команды чужого поколения исследования."""
    _, connection, _, _ = finalization_database

    original_run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=original_run_id,
    )

    context = replace(
        complete_request.context,
        **{field: value},
    )

    invalid_request = replace(
        complete_request,
        context=context,
    )

    response = await finalization_adapter.complete(
        request=invalid_request,
    )

    assert response.status == FinalizationStatus.LEASE_LOST

    assert response.run_status is None

    assert response.finalized_at is None

    assert response.event_seq is None

    after = await read_research_state(
        connection,
        run_id=original_run_id,
    )

    assert after == before


async def test_finalization_rejects_expired_lease(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Запрещает завершать исследование после истечения Lease."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    await connection.execute(
        """
        UPDATE public.ai_run_leases
        SET heartbeat_at = clock_timestamp() - INTERVAL '10 seconds',
            lease_until = clock_timestamp() - INTERVAL '1 second'
        WHERE run_id = $1
        """,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.LEASE_LOST

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


async def test_finalization_rejects_cancel_requested(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Запрещает финализацию после запроса отмены."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET cancel_requested = TRUE,
            cancel_requested_at = clock_timestamp()
        WHERE run_id = $1
        """,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.CANCEL_REQUESTED

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


async def test_concurrent_same_finalization_command(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Применяет одинаковую конкурентную команду только один раз."""
    _, connection, _, _ = finalization_database

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    async with asyncio.timeout(10):
        first, second = await asyncio.gather(
            finalization_adapter.complete(
                request=complete_request,
            ),
            finalization_adapter.complete(
                request=complete_request,
            ),
        )

    assert first.status == FinalizationStatus.APPLIED

    assert second == first

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)

    assert len(after["events"]) == (len(before["events"]) + 1)

    assert after["lease"] is None


async def test_concurrent_different_complete_commands(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Разрешает только одну команду финализации поколения."""
    _, connection, _, _ = finalization_database

    second_request = replace(
        complete_request,
        context=replace(
            complete_request.context,
            finalization_request_id=uuid4(),
        ),
    )

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    async with asyncio.timeout(10):
        responses = await asyncio.gather(
            finalization_adapter.complete(
                request=complete_request,
            ),
            finalization_adapter.complete(
                request=second_request,
            ),
        )

    statuses = [response.status for response in responses]

    assert (
        statuses.count(
            FinalizationStatus.APPLIED,
        )
        == 1
    )

    assert (
        statuses.count(
            FinalizationStatus.LEASE_LOST,
        )
        == 1
    )

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)

    assert len(after["events"]) == (len(before["events"]) + 1)


async def test_concurrent_complete_and_fail(
    finalization_database,
    finalization_adapter,
    complete_request,
    fail_request,
):
    """Не допускает двух конкурирующих терминальных переходов."""
    _, connection, _, _ = finalization_database

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    async with asyncio.timeout(10):
        responses = await asyncio.gather(
            finalization_adapter.complete(
                request=complete_request,
            ),
            finalization_adapter.fail(
                request=fail_request,
            ),
        )

    applied = [
        response
        for response in responses
        if response.status == FinalizationStatus.APPLIED
    ]

    rejected = [
        response
        for response in responses
        if response.status == FinalizationStatus.LEASE_LOST
    ]

    assert len(applied) == 1

    assert len(rejected) == 1

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after["run"]["status"] == (applied[0].run_status.value)

    assert after["lease"] is None

    assert after["result"] is not None

    assert len(after["events"]) == (len(before["events"]) + 1)

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)


@pytest.mark.parametrize(
    ("table_name", "operation"),
    [
        ("ai_run_results", "INSERT"),
        ("ai_run_events", "INSERT"),
        ("ai_tenant_capacity", "UPDATE"),
        ("ai_capacity_shard", "UPDATE"),
        ("ai_run_leases", "DELETE"),
    ],
)
async def test_finalization_rolls_back_on_database_failure(
    finalization_database,
    finalization_adapter,
    complete_request,
    table_name,
    operation,
):
    """Откатывает всю транзакцию при ошибке сохранения."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    await connection.execute(
        """
        CREATE FUNCTION public.test_reject_finalization()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS
        $$
        BEGIN
            RAISE EXCEPTION
                'Injected finalization failure';
        END;
        $$
        """,
    )

    # Идентификаторы берутся только из параметров теста.
    await connection.execute(
        f"""
        CREATE TRIGGER test_reject_finalization
        BEFORE {operation}
        ON public.{table_name}
        FOR EACH ROW
        EXECUTE FUNCTION public.test_reject_finalization()
        """,
    )

    try:
        with pytest.raises(
            DBAPIError,
            match="Injected finalization failure",
        ):
            await finalization_adapter.complete(
                request=complete_request,
            )

    finally:
        await connection.execute(
            f"""
            DROP TRIGGER test_reject_finalization
            ON public.{table_name}
            """,
        )

        await connection.execute(
            """
            DROP FUNCTION public.test_reject_finalization()
            """,
        )

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    receipt_count = await connection.fetchval(
        """
        SELECT COUNT(*)
        FROM public.ai_execution_commands
        WHERE command_type = 'research_finalization'
          AND caller_id = $1
          AND command_id = $2
        """,
        complete_request.context.worker_id,
        complete_request.context.finalization_request_id,
    )

    assert receipt_count == 0

    # После устранения ошибки та же команда должна примениться.
    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.APPLIED
