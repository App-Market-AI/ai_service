import asyncio
import os
from uuid import UUID

import asyncpg
import pytest

from src.domain.research.enums import ResearchStatus
from src.domain.research.finalization import FinalizationStatus
from tests.helpers.finalization import read_research_state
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


async def lock_research(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
) -> None:
    """Захватывает эксклюзивную блокировку исследования."""
    locked_run_id = await connection.fetchval(
        """
        SELECT run_id
        FROM public.ai_research_runs
        WHERE run_id = $1
        FOR UPDATE
        """,
        run_id,
    )

    assert locked_run_id == run_id


async def lock_lease(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
) -> None:
    """Захватывает эксклюзивную блокировку Worker Lease."""
    locked_run_id = await connection.fetchval(
        """
        SELECT run_id
        FROM public.ai_run_leases
        WHERE run_id = $1
        FOR UPDATE
        """,
        run_id,
    )

    assert locked_run_id == run_id


async def wait_until_finalization_is_blocked(
    connection: asyncpg.Connection,
    *,
    task: asyncio.Task,
) -> int:
    """Ожидает подтверждённую PostgreSQL блокировку финализации."""
    blocker_pid = connection.get_server_pid()

    async with asyncio.timeout(1):
        while True:
            # Не используем устаревший snapshot статистики
            # внутри открытой транзакции.
            await connection.execute(
                "SELECT pg_stat_clear_snapshot()",
            )

            blocked_pid = await connection.fetchval(
                """
                SELECT activity.pid
                FROM pg_catalog.pg_stat_activity AS activity
                WHERE activity.datname = current_database()
                  AND activity.usename = 'ai_finalization'
                  AND activity.wait_event_type = 'Lock'
                  AND $1::INTEGER = ANY(
                      pg_catalog.pg_blocking_pids(
                          activity.pid
                      )
                  )
                LIMIT 1
                """,
                blocker_pid,
            )

            if blocked_pid is not None:
                assert not task.done()

                return int(blocked_pid)

            if task.done():
                # Если адаптер завершился с ошибкой,
                # сохраняем оригинальное исключение.
                task.result()

                pytest.fail(
                    "Finalization completed before waiting for lock",
                )

            await asyncio.sleep(0.01)

    raise AssertionError(
        "Finalization did not wait for PostgreSQL lock",
    )


async def assert_research_not_finalized(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
    before: dict,
) -> dict:
    """Проверяет отсутствие частичной финализации."""
    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "running"

    assert after["run"]["finished_at"] is None

    assert after["run"]["result_kind"] is None

    assert after["run"]["error_code"] is None

    assert after["run"]["event_seq"] == (before["run"]["event_seq"])

    assert after["lease"] is not None

    assert after["result"] is None

    assert after["events"] == before["events"]

    assert after["tenant"] == before["tenant"]

    assert after["shard"] == before["shard"]

    return after


async def test_finalization_waits_for_research_lock(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Ожидает освобождение блокировки перед финализацией."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.TaskGroup() as task_group, connection.transaction():
        await lock_research(
            connection,
            run_id=run_id,
        )

        task = task_group.create_task(
            finalization_adapter.complete(
                request=complete_request,
            ),
        )

        blocked_pid = await wait_until_finalization_is_blocked(
            connection,
            task=task,
        )

        assert blocked_pid != connection.get_server_pid()

        assert not task.done()

        # После COMMIT административной транзакции
        # адаптер получает блокировку исследования.

    response = task.result()

    assert response.status == FinalizationStatus.APPLIED

    assert response.run_status == ResearchStatus.SUCCEEDED

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "succeeded"

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["run"]["event_seq"] == (before["run"]["event_seq"] + 1)

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)


async def test_finalization_rechecks_cancellation_after_lock(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Проверяет отмену исследования после ожидания блокировки."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["cancel_requested"] is False

    async with asyncio.TaskGroup() as task_group, connection.transaction():
        await lock_research(
            connection,
            run_id=run_id,
        )

        task = task_group.create_task(
            finalization_adapter.complete(
                request=complete_request,
            ),
        )

        await wait_until_finalization_is_blocked(
            connection,
            task=task,
        )

        # Пока финализация ожидает блокировку,
        # пользователь запрашивает отмену исследования.
        await connection.execute(
            """
                UPDATE public.ai_research_runs
                SET
                    cancel_requested = TRUE,
                    cancel_requested_at = clock_timestamp()
                WHERE run_id = $1
                """,
            run_id,
        )

    response = task.result()

    assert response.status == FinalizationStatus.CANCEL_REQUESTED

    assert response.run_status is None

    assert response.finalized_at is None

    assert response.event_seq is None

    after = await assert_research_not_finalized(
        connection,
        run_id=run_id,
        before=before,
    )

    assert after["run"]["cancel_requested"] is True

    assert after["run"]["cancel_requested_at"] is not None


async def test_finalization_rechecks_expired_deadline_after_lock(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Проверяет актуальность Deadline после ожидания блокировки."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.TaskGroup() as task_group, connection.transaction():
        await lock_research(
            connection,
            run_id=run_id,
        )

        task = task_group.create_task(
            finalization_adapter.complete(
                request=complete_request,
            ),
        )

        await wait_until_finalization_is_blocked(
            connection,
            task=task,
        )

        # Имитируем истечение Deadline во время
        # ожидания блокировки финализацией.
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

    response = task.result()

    assert response.status == FinalizationStatus.DEADLINE_EXCEEDED

    assert response.run_status is None

    assert response.finalized_at is None

    assert response.event_seq is None

    after = await assert_research_not_finalized(
        connection,
        run_id=run_id,
        before=before,
    )

    database_now = await connection.fetchval(
        "SELECT clock_timestamp()",
    )

    assert after["run"]["deadline_at"] < database_now


async def test_finalization_rechecks_expired_lease_after_lock(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Проверяет актуальность Lease после ожидания блокировки."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.TaskGroup() as task_group, connection.transaction():
        # Соблюдаем существующий порядок блокировок:
        # сначала Research Run, затем Worker Lease.
        await lock_research(
            connection,
            run_id=run_id,
        )

        await lock_lease(
            connection,
            run_id=run_id,
        )

        task = task_group.create_task(
            finalization_adapter.complete(
                request=complete_request,
            ),
        )

        await wait_until_finalization_is_blocked(
            connection,
            task=task,
        )

        # Имитируем потерю актуального Lease,
        # пока финализация ожидает Research Lock.
        await connection.execute(
            """
                UPDATE public.ai_run_leases
                SET
                    heartbeat_at =
                        clock_timestamp() - INTERVAL '10 seconds',
                    lease_until =
                        clock_timestamp() - INTERVAL '1 second'
                WHERE run_id = $1
                """,
            run_id,
        )

    response = task.result()

    assert response.status == FinalizationStatus.LEASE_LOST

    assert response.run_status is None

    assert response.finalized_at is None

    assert response.event_seq is None

    after = await assert_research_not_finalized(
        connection,
        run_id=run_id,
        before=before,
    )

    database_now = await connection.fetchval(
        "SELECT clock_timestamp()",
    )

    assert after["lease"]["lease_until"] < database_now


async def test_finalization_rechecks_lease_after_lease_lock(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Проверяет Lease после блокировки непосредственно его строки."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.TaskGroup() as task_group, connection.transaction():
        # Намеренно блокируем только Lease.
        # Адаптер сможет захватить Capacity и Research Run,
        # но будет ожидать освобождения Worker Lease.
        await lock_lease(
            connection,
            run_id=run_id,
        )

        task = task_group.create_task(
            finalization_adapter.complete(
                request=complete_request,
            ),
        )

        await wait_until_finalization_is_blocked(
            connection,
            task=task,
        )

        await connection.execute(
            """
                UPDATE public.ai_run_leases
                SET
                    heartbeat_at =
                        clock_timestamp() - INTERVAL '10 seconds',
                    lease_until =
                        clock_timestamp() - INTERVAL '1 second'
                WHERE run_id = $1
                """,
            run_id,
        )

    response = task.result()

    assert response.status == FinalizationStatus.LEASE_LOST

    assert response.run_status is None

    assert response.finalized_at is None

    assert response.event_seq is None

    await assert_research_not_finalized(
        connection,
        run_id=run_id,
        before=before,
    )


async def test_fail_research_rechecks_cancellation_after_lock(
    finalization_database,
    finalization_adapter,
    fail_request,
):
    """Не позволяет FailResearch обходить конкурентную отмену."""
    _, connection, _, _ = finalization_database

    run_id = fail_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with asyncio.TaskGroup() as task_group, connection.transaction():
        await lock_research(
            connection,
            run_id=run_id,
        )

        task = task_group.create_task(
            finalization_adapter.fail(
                request=fail_request,
            ),
        )

        await wait_until_finalization_is_blocked(
            connection,
            task=task,
        )

        await connection.execute(
            """
                UPDATE public.ai_research_runs
                SET
                    cancel_requested = TRUE,
                    cancel_requested_at = clock_timestamp()
                WHERE run_id = $1
                """,
            run_id,
        )

    response = task.result()

    assert response.status == FinalizationStatus.CANCEL_REQUESTED

    assert response.run_status is None

    assert response.finalized_at is None

    assert response.event_seq is None

    after = await assert_research_not_finalized(
        connection,
        run_id=run_id,
        before=before,
    )

    assert after["run"]["cancel_requested"] is True


async def test_finalization_after_blocking_transaction_rollback(
    finalization_database,
    finalization_adapter,
    complete_request,
):
    """Использует исходное состояние после отката блокирующей транзакции."""
    _, connection, _, _ = finalization_database

    run_id = complete_request.context.run_id

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    transaction = connection.transaction()

    await transaction.start()

    try:
        await lock_research(
            connection,
            run_id=run_id,
        )

        async with asyncio.TaskGroup() as task_group:
            try:
                task = task_group.create_task(
                    finalization_adapter.complete(
                        request=complete_request,
                    ),
                )

                await wait_until_finalization_is_blocked(
                    connection,
                    task=task,
                )

                # Изменение существует только внутри
                # незавершённой административной транзакции.
                await connection.execute(
                    """
                    UPDATE public.ai_research_runs
                    SET
                        cancel_requested = TRUE,
                        cancel_requested_at = clock_timestamp()
                    WHERE run_id = $1
                    """,
                    run_id,
                )

            finally:
                # Отмена не должна стать видимой финализации.
                await transaction.rollback()

    finally:
        if connection.is_in_transaction():
            await transaction.rollback()

    response = task.result()

    assert response.status == FinalizationStatus.APPLIED

    assert response.run_status == ResearchStatus.SUCCEEDED

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "succeeded"

    assert after["run"]["cancel_requested"] is False

    assert after["run"]["cancel_requested_at"] is None

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["run"]["event_seq"] == (before["run"]["event_seq"] + 1)

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)
