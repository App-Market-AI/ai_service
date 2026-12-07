import asyncio
import json
import os
from secrets import token_hex
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from src.application.schemas.heartbeat import (
    HeartbeatBatchDTO,
    HeartbeatItemDTO,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import FinalizationStatus
from src.domain.research.finalization_errors import (
    FinalizationReservationsPendingError,
)
from src.domain.research.heartbeat import (
    LeaseHeartbeatStatus,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import (
    build_claim,
    create_claim_adapter,
    create_heartbeat_adapter,
    execute_claim,
    open_execution_pool,
    set_role_password,
)
from tests.helpers.finalization import (
    build_complete,
    read_research_state,
)
from tests.integration import (
    test_transactional_finalization as fixtures,
)

# Регистрируем общие fixtures транзакционной финализации.
finalization_database = fixtures.finalization_database
finalization_claim_pool = fixtures.finalization_claim_pool
finalization_session_factory = fixtures.finalization_session_factory
finalization_adapter = fixtures.finalization_adapter
claimed_research = fixtures.claimed_research
complete_request = fixtures.complete_request
fail_request = fixtures.fail_request


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_POSTGRES_FINALIZATION_TESTS") != "1",
        reason="Requires isolated PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def heartbeat_execution_pool(
    finalization_database,
):
    """Создаёт защищённый PostgreSQL Pool для Heartbeat."""
    database, connection, _, _ = finalization_database

    password = token_hex(32)

    await set_role_password(
        connection,
        role=PostgresRuntimeRole.EXECUTION,
        password=password,
    )

    try:
        async with open_execution_pool(
            database=database,
            role=PostgresRuntimeRole.EXECUTION,
            password=password,
        ) as postgres:
            yield postgres

    finally:
        await set_role_password(
            connection,
            role=PostgresRuntimeRole.EXECUTION,
            password=None,
        )


@pytest.fixture
def heartbeat_adapter(
    heartbeat_execution_pool,
):
    """Создаёт настоящий транзакционный адаптер Heartbeat."""
    return create_heartbeat_adapter(
        heartbeat_execution_pool,
    )


@pytest.fixture
def claim_adapter(
    finalization_claim_pool,
):
    """Создаёт настоящий адаптер Claim и Reclaim."""
    return create_claim_adapter(
        finalization_claim_pool,
    )


@pytest.fixture
def heartbeat_request(
    claimed_research,
):
    """Создаёт Heartbeat для текущего поколения исследования."""
    return HeartbeatBatchDTO(
        worker_id=claimed_research.worker_id,
        items=(
            HeartbeatItemDTO(
                run_id=claimed_research.run_id,
                tenant_id=claimed_research.tenant_id,
                fence=claimed_research.fence,
            ),
        ),
    )


async def initialize_finalization_context(
    session,
    request,
):
    """Устанавливает контекст защищённой транзакции."""
    context = request.context

    await session.execute(
        text(
            """
            SELECT
                set_config(
                    'app.tenant_id',
                    :tenant_id,
                    true
                ),
                set_config(
                    'app.worker_id',
                    :worker_id,
                    true
                ),
                set_config(
                    'app.run_id',
                    :run_id,
                    true
                ),
                set_config(
                    'app.fence',
                    :fence,
                    true
                ),
                set_config(
                    'app.finalization_request_id',
                    :request_id,
                    true
                )
            """,
        ),
        {
            "tenant_id": str(context.tenant_id),
            "worker_id": context.worker_id,
            "run_id": str(context.run_id),
            "fence": str(context.fence),
            "request_id": str(
                context.finalization_request_id,
            ),
        },
    )


async def expire_lease(
    connection,
    run_id,
):
    """Устанавливает истёкший Lease текущего поколения."""
    await connection.execute(
        """
        UPDATE public.ai_run_leases
        SET
            heartbeat_at =
                clock_timestamp() - INTERVAL '120 seconds',
            lease_until =
                clock_timestamp() - INTERVAL '60 seconds'
        WHERE run_id = $1
        """,
        run_id,
    )


async def read_finalization_receipt(
    connection,
    request,
):
    """Получает durable запись команды финализации."""
    context = request.context

    return await connection.fetchrow(
        """
        SELECT *
        FROM public.ai_execution_commands
        WHERE command_type = 'research_finalization'
          AND caller_id = $1
          AND command_id = $2
        """,
        context.worker_id,
        context.finalization_request_id,
    )


async def test_finalization_rejects_expired_deadline(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Запрещает финализацию после истечения Deadline."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    # Переносим временные границы исследования в прошлое.
    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET
            created_at =
                clock_timestamp() - INTERVAL '10 minutes',
            started_at =
                clock_timestamp() - INTERVAL '5 minutes',
            deadline_at =
                clock_timestamp() - INTERVAL '1 second'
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

    assert response.status == FinalizationStatus.DEADLINE_EXCEEDED

    assert response.run_status is None
    assert response.finalized_at is None
    assert response.event_seq is None

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    receipt = await read_finalization_receipt(
        connection,
        complete_request,
    )

    assert receipt is not None
    assert receipt["completed_at"] is not None

    saved_response = json.loads(
        receipt["response"],
    )

    assert saved_response["status"] == "deadline_exceeded"


async def test_finalization_rejects_active_reservations(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Не завершает исследование с активными резервированиями."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET
            budget_reserved_usd = 0.000001,
            tokens_reserved = 1,
            llm_calls_reserved = 1
        WHERE run_id = $1
        """,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    with pytest.raises(
        FinalizationReservationsPendingError,
    ):
        await finalization_adapter.complete(
            request=complete_request,
        )

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    # Временная ошибка не должна фиксировать Command Receipt.
    receipt = await read_finalization_receipt(
        connection,
        complete_request,
    )

    assert receipt is None

    # Имитируем разрешение активных резервирований.
    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET
            budget_reserved_usd = 0,
            tokens_reserved = 0,
            llm_calls_reserved = 0
        WHERE run_id = $1
        """,
        run_id,
    )

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.APPLIED

    assert response.run_status == ResearchStatus.SUCCEEDED


async def test_finalization_rejects_unknown_reservations(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Запрещает финализацию неразрешённого учёта ресурсов."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET
            budget_unknown_usd = 0.000001,
            tokens_unknown = 1,
            llm_calls_unknown = 1
        WHERE run_id = $1
        """,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    with pytest.raises(
        FinalizationReservationsPendingError,
    ):
        await finalization_adapter.complete(
            request=complete_request,
        )

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    receipt = await read_finalization_receipt(
        connection,
        complete_request,
    )

    assert receipt is None


async def test_fail_research_rejects_active_reservations(
    finalization_database,
    finalization_adapter,
    fail_request,
):
    """Не позволяет FailResearch обходить ресурсный учёт."""
    _, connection, _, _ = finalization_database

    run_id = fail_request.context.run_id

    await connection.execute(
        """
        UPDATE public.ai_research_runs
        SET llm_calls_reserved = 1
        WHERE run_id = $1
        """,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    with pytest.raises(
        FinalizationReservationsPendingError,
    ):
        await finalization_adapter.fail(
            request=fail_request,
        )

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    receipt = await read_finalization_receipt(
        connection,
        fail_request,
    )

    assert receipt is None


async def test_completed_receipt_is_immutable(
    finalization_database,
    finalization_adapter,
    finalization_session_factory,
    complete_request,
):
    """Запрещает изменение завершённого Command Receipt."""
    _, connection, _, _ = finalization_database

    original_response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert original_response.status == FinalizationStatus.APPLIED

    before = await read_finalization_receipt(
        connection,
        complete_request,
    )

    assert before is not None

    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_finalization_context(
                    session,
                    complete_request,
                )

                await session.execute(
                    text(
                        """
                        UPDATE public.ai_execution_commands
                        SET response =
                            response || jsonb_build_object('modified', TRUE)
                        WHERE command_type =
                            'research_finalization'
                          AND caller_id = :worker_id
                          AND command_id = :request_id
                        """,
                    ),
                    {
                        "worker_id": (complete_request.context.worker_id),
                        "request_id": (
                            complete_request.context.finalization_request_id
                        ),
                    },
                )

        assert captured.value.orig.sqlstate == "42501"

    after = await read_finalization_receipt(
        connection,
        complete_request,
    )

    assert after == before

    replayed = await finalization_adapter.complete(
        request=complete_request,
    )

    assert replayed == original_response


async def test_finalization_cannot_insert_arbitrary_event(
    finalization_database,
    finalization_adapter,
    finalization_session_factory,
    complete_request,
):
    """Запрещает создание произвольного события исследования."""
    _, connection, _, _ = finalization_database

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.APPLIED

    assert response.event_seq is not None
    assert response.finalized_at is not None

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    async with finalization_session_factory() as session:
        with pytest.raises(DBAPIError) as captured:
            async with session.begin():
                await initialize_finalization_context(
                    session,
                    complete_request,
                )

                await session.execute(
                    text(
                        """
                        INSERT INTO public.ai_run_events (
                            run_id,
                            seq,
                            type,
                            payload,
                            created_at
                        )
                        VALUES (
                            :run_id,
                            :seq,
                            'run_started',
                            '{}'::JSONB,
                            :created_at
                        )
                        """,
                    ),
                    {
                        "run_id": (complete_request.context.run_id),
                        "seq": response.event_seq + 1,
                        "created_at": response.finalized_at,
                    },
                )

        assert captured.value.orig.sqlstate == "42501"

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after == before


async def test_heartbeat_after_finalization(
    finalization_database,
    finalization_adapter,
    heartbeat_adapter,
    complete_request,
    heartbeat_request,
):
    """Не позволяет Heartbeat восстановить удалённый Lease."""
    _, connection, _, _ = finalization_database

    finalization = await finalization_adapter.complete(
        request=complete_request,
    )

    assert finalization.status == FinalizationStatus.APPLIED

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert before["lease"] is None

    heartbeat = await heartbeat_adapter.heartbeat_batch(
        request=heartbeat_request,
    )

    assert heartbeat.extended_count == 0

    assert heartbeat.results[0].status == LeaseHeartbeatStatus.LEASE_LOST

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after == before


async def test_finalization_after_heartbeat(
    finalization_database,
    finalization_adapter,
    heartbeat_adapter,
    complete_request,
    heartbeat_request,
):
    """Позволяет завершить исследование после продления Lease."""
    _, connection, _, _ = finalization_database

    heartbeat = await heartbeat_adapter.heartbeat_batch(
        request=heartbeat_request,
    )

    assert heartbeat.extended_count == 1

    assert heartbeat.results[0].status == LeaseHeartbeatStatus.EXTENDED

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.APPLIED

    state = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert state["run"]["status"] == "succeeded"

    assert state["lease"] is None
    assert state["result"] is not None


async def test_concurrent_heartbeat_and_finalization(
    finalization_database,
    finalization_adapter,
    heartbeat_adapter,
    complete_request,
    heartbeat_request,
):
    """Проверяет конкурентную работу Heartbeat и Finalization."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.timeout(10):
        finalization, heartbeat = await asyncio.gather(
            finalization_adapter.complete(
                request=complete_request,
            ),
            heartbeat_adapter.heartbeat_batch(
                request=heartbeat_request,
            ),
        )

    assert finalization.status == FinalizationStatus.APPLIED

    assert heartbeat.results[0].status in {
        LeaseHeartbeatStatus.EXTENDED,
        LeaseHeartbeatStatus.LEASE_LOST,
    }

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "succeeded"

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)

    assert len(after["events"]) == (len(before["events"]) + 1)

    # Повторный Heartbeat после COMMIT обязан потерять владение.
    second_heartbeat = await heartbeat_adapter.heartbeat_batch(
        request=heartbeat_request,
    )

    assert second_heartbeat.extended_count == 0

    assert second_heartbeat.results[0].status == LeaseHeartbeatStatus.LEASE_LOST

    final_state = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert final_state == after


async def test_reclaim_after_successful_finalization(
    finalization_database,
    finalization_adapter,
    claim_adapter,
    complete_request,
):
    """Не позволяет Reclaim назначить терминальное исследование."""
    _, connection, _, _ = finalization_database

    response = await finalization_adapter.complete(
        request=complete_request,
    )

    assert response.status == FinalizationStatus.APPLIED

    before = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    claim = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert claim.finalized
    assert not claim.assignments

    after = await read_research_state(
        connection,
        run_id=complete_request.context.run_id,
    )

    assert after == before


async def test_old_worker_cannot_finalize_reclaimed_research(
    finalization_database,
    finalization_adapter,
    claim_adapter,
    complete_request,
    claimed_research,
):
    """Запрещает старому Worker завершить новое поколение."""
    _, connection, _, _ = finalization_database

    run_id = claimed_research.run_id

    await expire_lease(
        connection,
        run_id,
    )

    claim = await execute_claim(
        claim_adapter,
        build_claim(
            worker_id="worker-02",
            max_n=1,
        ),
    )

    assert claim.finalized
    assert len(claim.assignments) == 1

    assignment = claim.assignments[0]

    assert assignment.run_id == run_id

    assert assignment.worker_id == "worker-02"

    assert assignment.fence == (claimed_research.fence + 1)

    assert assignment.attempt == (claimed_research.attempt + 1)

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    # Старое поколение не имеет права завершать исследование.
    rejected = await finalization_adapter.complete(
        request=complete_request,
    )

    assert rejected.status == FinalizationStatus.LEASE_LOST

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    # Новое поколение может успешно завершить исследование.
    new_request = build_complete(
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        worker_id=assignment.worker_id,
        fence=assignment.fence,
        finalization_request_id=uuid4(),
    )

    applied = await finalization_adapter.complete(
        request=new_request,
    )

    assert applied.status == FinalizationStatus.APPLIED

    assert applied.run_status == ResearchStatus.SUCCEEDED

    final_state = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert final_state["lease"] is None

    assert final_state["result"] is not None

    assert final_state["run"]["fence"] == assignment.fence

    assert final_state["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert final_state["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)


async def test_concurrent_reclaim_and_stale_finalization(
    finalization_database,
    finalization_adapter,
    claim_adapter,
    complete_request,
    claimed_research,
):
    """Проверяет конкуренцию Reclaim и финализации старого Worker."""
    _, connection, _, _ = finalization_database

    run_id = claimed_research.run_id

    await expire_lease(
        connection,
        run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.timeout(10):
        rejected, claim = await asyncio.gather(
            finalization_adapter.complete(
                request=complete_request,
            ),
            execute_claim(
                claim_adapter,
                build_claim(
                    worker_id="worker-02",
                    max_n=1,
                ),
            ),
        )

    assert rejected.status == FinalizationStatus.LEASE_LOST

    # Claim использует SKIP LOCKED, поэтому допускается пустая
    # выборка, если Finalization первой заблокировала исследование.
    if not claim.assignments:
        claim = await execute_claim(
            claim_adapter,
            build_claim(
                worker_id="worker-02",
                max_n=1,
            ),
        )

    assert claim.finalized
    assert len(claim.assignments) == 1

    assignment = claim.assignments[0]

    assert assignment.run_id == run_id

    assert assignment.fence == (claimed_research.fence + 1)

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "running"

    assert after["run"]["fence"] == assignment.fence

    assert after["lease"] is not None

    assert after["lease"]["worker_id"] == "worker-02"

    assert after["result"] is None

    # Reclaim не должен повторно занимать Capacity.
    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"])

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"])

    # Повтор старой команды обязан вернуть исходный отказ.
    replayed = await finalization_adapter.complete(
        request=complete_request,
    )

    assert replayed == rejected
