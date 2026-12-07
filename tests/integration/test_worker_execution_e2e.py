import asyncio
import json
import os
from collections.abc import Callable

import pytest

from tests.helpers.finalization import read_research_state
from tests.helpers.worker_subprocess import (
    WorkerProcess,
    start_worker_process,
)
from tests.integration import (
    test_finalization_grpc_e2e as fixtures,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)

finalization_database = fixtures.finalization_database

finalization_server = fixtures.finalization_server

service_credentials = fixtures.service_credentials


pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_WORKER_EXECUTION_E2E_TESTS") != "1",
        reason="Requires AI Service and AI Worker environments",
    ),
]


TENANT_ID = 125

WORKER_ID = "worker-01"


async def wait_research_state(
    *,
    connection,
    run_id,
    worker: WorkerProcess,
    predicate: Callable[[dict], bool],
    timeout_seconds: float = 15,
) -> dict:
    """Ожидает согласованное состояние исследования."""
    last_state = None

    try:
        async with asyncio.timeout(timeout_seconds):
            while True:
                worker.ensure_running()

                last_state = await read_research_state(
                    connection,
                    run_id=run_id,
                )

                if predicate(last_state):
                    return last_state

                await asyncio.sleep(0.05)

    except TimeoutError:
        raise AssertionError(
            "Expected research state was not reached\n"
            f"Last state: {last_state}\n"
            f"Worker logs:\n{worker.read_logs()}",
        ) from None


def assert_worker_report(report: dict) -> None:
    """Проверяет освобождение локальных ресурсов Worker."""
    assert report["pipeline_calls"] == 1

    assert report["acquired_slots"] == 0

    assert report["available_slots"] == 1

    assert report["supervisor_running"] is False


def assert_terminal_state(
    *,
    before: dict,
    after: dict,
    expected_status: str,
) -> None:
    """Проверяет терминальное состояние и освобождение Capacity."""
    assert after["run"]["status"] == expected_status

    assert after["run"]["attempt"] == 1

    assert after["run"]["fence"] == 1

    assert after["run"]["finished_at"] is not None

    assert after["lease"] is None

    assert after["result"] is not None

    # После завершения Capacity должен вернуться
    # к значению, существовавшему до назначения исследования.
    assert after["tenant"]["active_runs"] == before["tenant"]["active_runs"]

    assert after["shard"]["active_runs"] == before["shard"]["active_runs"]

    assert after["tenant"]["pending_runs"] == before["tenant"]["pending_runs"] - 1

    assert after["shard"]["pending_runs"] == before["shard"]["pending_runs"] - 1

    # Проверяем уникальность последовательности событий.
    event_sequences = [event["seq"] for event in after["events"]]

    assert event_sequences == sorted(
        set(event_sequences),
    )

    assert event_sequences[-1] == (after["run"]["event_seq"])

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1


async def test_worker_completes_research(
    finalization_database,
    finalization_server,
    service_credentials,
    tmp_path,
):
    """Проверяет полный цикл успешного выполнения исследования."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["status"] == "accepted"

    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
    ) as worker:
        context = await worker.wait_pipeline_started()

        assert context["run_id"] == str(run_id)

        assert context["tenant_id"] == str(TENANT_ID)

        assert context["worker_id"] == WORKER_ID

        assert context["attempt"] == 1

        assert context["fence"] == 1

        assert context["query"]

        running = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert running["run"]["status"] == "running"

        assert running["lease"] is not None

        assert running["lease"]["worker_id"] == WORKER_ID

        assert running["lease"]["fence"] == 1

        assert running["tenant"]["active_runs"] == (before["tenant"]["active_runs"] + 1)

        assert running["shard"]["active_runs"] == (before["shard"]["active_runs"] + 1)

        worker.release_pipeline()

        after = await wait_research_state(
            connection=connection,
            run_id=run_id,
            worker=worker,
            predicate=lambda state: state["run"]["status"] == "succeeded",
        )

        assert_terminal_state(
            before=before,
            after=after,
            expected_status="succeeded",
        )

        result = after["result"]

        assert result["result_schema_version"] == 1

        answer = result["answer"]

        # asyncpg по умолчанию может возвращать JSONB как str.
        if isinstance(answer, str):
            answer = json.loads(answer)

        assert answer["answer"] == ("E2E research completed")

        assert answer["run_id"] == str(run_id)

        assert answer["fence"] == 1

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(report)


async def test_worker_finalizes_pipeline_failure(
    finalization_database,
    finalization_server,
    service_credentials,
    tmp_path,
):
    """Проверяет завершение исследования с ошибкой Pipeline."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="failure",
    ) as worker:
        await worker.wait_pipeline_started()

        worker.release_pipeline()

        after = await wait_research_state(
            connection=connection,
            run_id=run_id,
            worker=worker,
            predicate=lambda state: state["run"]["status"] == "failed",
        )

        assert_terminal_state(
            before=before,
            after=after,
            expected_status="failed",
        )

        assert after["run"]["error_code"] == "internal_error"

        assert after["result"]["answer"] is None

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(report)


async def test_worker_heartbeat_extends_active_lease(
    finalization_database,
    finalization_server,
    service_credentials,
    tmp_path,
):
    """Проверяет настоящий Heartbeat во время выполнения Pipeline."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
    ) as worker:
        await worker.wait_pipeline_started()

        running = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert running["lease"] is not None

        initial_heartbeat_at = running["lease"]["heartbeat_at"]

        initial_lease_until = running["lease"]["lease_until"]

        extended = await wait_research_state(
            connection=connection,
            run_id=run_id,
            worker=worker,
            predicate=lambda state: (
                state["run"]["status"] == "running"
                and state["lease"] is not None
                and state["lease"]["heartbeat_at"] > initial_heartbeat_at
                and state["lease"]["lease_until"] > initial_lease_until
            ),
        )

        assert extended["lease"]["worker_id"] == WORKER_ID

        assert extended["lease"]["fence"] == 1

        assert extended["run"]["attempt"] == 1

        assert extended["run"]["fence"] == 1

        worker.release_pipeline()

        after = await wait_research_state(
            connection=connection,
            run_id=run_id,
            worker=worker,
            predicate=lambda state: state["run"]["status"] == "succeeded",
        )

        assert_terminal_state(
            before=before,
            after=after,
            expected_status="succeeded",
        )

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(report)


async def test_worker_gracefully_drains_active_research(
    finalization_database,
    finalization_server,
    service_credentials,
    tmp_path,
):
    """Проверяет завершение активного исследования при Shutdown."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
    ) as worker:
        await worker.wait_pipeline_started()

        running = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert running["run"]["status"] == "running"

        assert running["lease"] is not None

        initial_heartbeat_at = running["lease"]["heartbeat_at"]

        # Запрашиваем Shutdown, пока Pipeline ещё выполняется.
        worker.request_shutdown()

        # Heartbeat должен продолжать работать
        # в течение Graceful Drain.
        await wait_research_state(
            connection=connection,
            run_id=run_id,
            worker=worker,
            predicate=lambda state: (
                state["run"]["status"] == "running"
                and state["lease"] is not None
                and state["lease"]["heartbeat_at"] > initial_heartbeat_at
            ),
            timeout_seconds=3,
        )

        worker.release_pipeline()

        report = await worker.wait_shutdown()

        assert_worker_report(report)

        after = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert_terminal_state(
            before=before,
            after=after,
            expected_status="succeeded",
        )


async def test_worker_crash_preserves_recoverable_research(
    finalization_database,
    finalization_server,
    service_credentials,
    tmp_path,
):
    """Сохраняет исследование после аварийного завершения Worker."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
    ) as worker:
        await worker.wait_pipeline_started()

        running = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert running["run"]["status"] == "running"

        assert running["run"]["attempt"] == 1

        assert running["run"]["fence"] == 1

        assert running["lease"] is not None

        returncode = await worker.kill()

        assert returncode != 0

        after = await read_research_state(
            connection,
            run_id=run_id,
        )

        # Аварийное завершение процесса не является
        # основанием для самостоятельной финализации.
        assert after["run"]["status"] == "running"

        assert after["run"]["finished_at"] is None

        assert after["run"]["attempt"] == 1

        assert after["run"]["fence"] == 1

        assert after["result"] is None

        assert after["lease"] is not None

        assert after["lease"]["worker_id"] == running["lease"]["worker_id"]

        # Capacity сохраняется до серверного Reclaim
        # или завершения через Maintenance.
        assert after["tenant"]["active_runs"] == before["tenant"]["active_runs"] + 1

        assert after["shard"]["active_runs"] == before["shard"]["active_runs"] + 1

        terminal_events = [
            event for event in after["events"] if event["type"] == "run_finished"
        ]

        assert terminal_events == []
