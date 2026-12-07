import os

import pytest
import pytest_asyncio
from ai.v1 import ai_execution_pb2

from tests.helpers.finalization import read_research_state
from tests.helpers.finalization_faults import (
    FinalizationFaultInjector,
    FinalizationFaultMode,
    install_finalization_fault,
)
from tests.helpers.worker_subprocess import start_worker_process
from tests.integration import (
    test_finalization_grpc_e2e as fixtures,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)
from tests.integration.test_worker_execution_e2e import (
    assert_terminal_state,
    assert_worker_report,
)

finalization_database = fixtures.finalization_database
service_credentials = fixtures.service_credentials
finalization_server = fixtures.finalization_server

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_WORKER_EXECUTION_E2E_TESTS") != "1",
        reason="Requires AI Service and AI Worker environments",
    ),
]


TENANT_ID = 125


@pytest_asyncio.fixture
async def run_id(finalization_database):
    """Создаёт исследование для проверки отказоустойчивости."""
    _, connection, _ = finalization_database

    return await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )


@pytest.fixture
def fault_injector(
    monkeypatch,
    run_id,
    request,
):
    """Устанавливает Fault Injection до регистрации gRPC Handler."""
    injector = FinalizationFaultInjector(
        mode=request.param,
        expected_run_id=str(run_id),
    )

    install_finalization_fault(
        monkeypatch,
        injector,
    )

    return injector


@pytest.fixture
def execution_server_hooks(fault_injector):
    """Гарантирует установку Fault Injection до запуска сервера."""
    return fault_injector


@pytest.mark.parametrize(
    "fault_injector",
    [FinalizationFaultMode.DROP_FIRST_RESPONSE],
    indirect=True,
)
async def test_worker_replays_committed_finalization(
    finalization_database,
    finalization_server,
    service_credentials,
    fault_injector,
    run_id,
    tmp_path,
):
    """Повторяет команду после потери ответа без повторного COMMIT."""
    _, connection, _ = finalization_database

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
        heartbeat_interval=5,
        retry_base_delay=0.1,
        finalization_rpc_timeout=3,
        finalization_total_timeout=10,
    ) as worker:
        await worker.wait_pipeline_started()

        worker.release_pipeline()

        await fault_injector.wait_committed()

        await fault_injector.wait_replay()

        await worker.wait_log_event(
            "research_finalization_applied",
        )

        assert fault_injector.injected_faults == 1

        assert fault_injector.call_count == 2

        first_call, second_call = fault_injector.calls

        # Повторяется та же команда, а не новая финализация.
        assert first_call == second_call

        first_response, second_response = fault_injector.responses

        assert first_response == second_response

        assert second_response.result.status == (
            ai_execution_pb2.FINALIZATION_STATUS_APPLIED
        )

        after = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert_terminal_state(
            before=before,
            after=after,
            expected_status="succeeded",
        )

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(report)


@pytest.mark.parametrize(
    "fault_injector",
    [FinalizationFaultMode.DELAY_FIRST_RESPONSE],
    indirect=True,
)
async def test_worker_accepts_applied_after_lease_loss(
    finalization_database,
    finalization_server,
    service_credentials,
    fault_injector,
    run_id,
    tmp_path,
):
    """Принимает APPLIED после серверного LEASE_LOST."""
    _, connection, _ = finalization_database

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
        heartbeat_interval=0.25,
        finalization_rpc_timeout=8,
        finalization_total_timeout=12,
    ) as worker:
        await worker.wait_pipeline_started()

        try:
            worker.release_pipeline()

            await fault_injector.wait_committed()

            committed_state = await read_research_state(
                connection,
                run_id=run_id,
            )

            assert committed_state["run"]["status"] == "succeeded"

            assert committed_state["lease"] is None

            # Сервер уже завершил исследование, но Worker
            # ещё не получил ответ CompleteResearch.
            await fault_injector.wait_heartbeat_lease_lost(
                timeout_seconds=5,
            )

            # Подтверждаем обработку ответа самим Worker.
            await worker.wait_log_event(
                "research_ownership_lost_during_finalization",
                timeout_seconds=5,
            )

            assert fault_injector.call_count == 1

            worker.ensure_running()

        finally:
            fault_injector.release_response.set()

        await worker.wait_log_event(
            "research_finalization_applied",
        )

        assert fault_injector.call_count == 1

        assert fault_injector.injected_faults == 0

        after = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert_terminal_state(
            before=before,
            after=after,
            expected_status="succeeded",
        )

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(report)


@pytest.mark.parametrize(
    "fault_injector",
    [FinalizationFaultMode.DROP_RESPONSE_AFTER_DELAY],
    indirect=True,
)
async def test_worker_does_not_retry_after_lease_loss(
    finalization_database,
    finalization_server,
    service_credentials,
    fault_injector,
    run_id,
    tmp_path,
):
    """Запрещает повторный RPC после потери владения."""
    _, connection, _ = finalization_database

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
        heartbeat_interval=0.25,
        finalization_rpc_timeout=8,
        finalization_total_timeout=12,
    ) as worker:
        await worker.wait_pipeline_started()

        try:
            worker.release_pipeline()

            await fault_injector.wait_committed()

            await fault_injector.wait_heartbeat_lease_lost(
                timeout_seconds=5,
            )

            await worker.wait_log_event(
                "research_ownership_lost_during_finalization",
                timeout_seconds=5,
            )

        finally:
            fault_injector.release_response.set()

        await worker.wait_log_event(
            "research_finalization_outcome_unknown",
        )

        assert fault_injector.call_count == 1

        assert fault_injector.injected_faults == 1

        after = await read_research_state(
            connection,
            run_id=run_id,
        )

        # UNKNOWN является локальным результатом RPC.
        # Серверное исследование уже успешно завершилось.
        assert_terminal_state(
            before=before,
            after=after,
            expected_status="succeeded",
        )

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(report)

        # Проверяем отсутствие повторной команды до завершения.
        assert fault_injector.call_count == 1
