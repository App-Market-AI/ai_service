import asyncio
import os
import signal
from uuid import uuid4

import grpc
import pytest
from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
    ai_service_pb2,
)

from tests.helpers.finalization import read_research_state
from tests.helpers.worker_subprocess import start_worker_process
from tests.integration import (
    test_finalization_grpc_e2e as fixtures,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)
from tests.integration.test_transactional_reclaim import (
    expire_lease,
)
from tests.integration.test_worker_execution_e2e import (
    assert_worker_report,
    wait_research_state,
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

FIRST_WORKER_ID = "worker-01"

SECOND_WORKER_ID = "worker-02"


def assert_reclaimed_state(
    *,
    before: dict,
    reclaimed: dict,
) -> None:
    """Проверяет состояние повторно назначенного исследования."""
    run = reclaimed["run"]

    lease = reclaimed["lease"]

    assert run["status"] == "running"

    assert run["attempt"] == 2

    assert run["fence"] == 2

    assert run["finished_at"] is None

    assert reclaimed["result"] is None

    assert lease is not None

    assert lease["worker_id"] == SECOND_WORKER_ID

    assert lease["fence"] == 2

    # Reclaim не должен повторно резервировать Capacity.
    for scope in ("tenant", "shard"):
        assert reclaimed[scope]["active_runs"] == before[scope]["active_runs"] + 1

        assert reclaimed[scope]["pending_runs"] == before[scope]["pending_runs"] - 1


def assert_recovered_terminal_state(
    *,
    before: dict,
    after: dict,
) -> None:
    """Проверяет финализацию восстановленного исследования."""
    run = after["run"]

    assert run["status"] == "succeeded"

    assert run["attempt"] == 2

    assert run["fence"] == 2

    assert run["finished_at"] is not None

    assert run["error_code"] is None

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["result"]["result_schema_version"] == 1

    # Capacity освобождается ровно один раз.
    for scope in ("tenant", "shard"):
        assert after[scope]["active_runs"] == before[scope]["active_runs"]

        assert after[scope]["pending_runs"] == before[scope]["pending_runs"] - 1

    event_sequences = [event["seq"] for event in after["events"]]

    assert event_sequences == sorted(
        set(event_sequences),
    )

    assert event_sequences[-1] == run["event_seq"]

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1


async def send_stale_finalization(
    *,
    credentials,
    grpc_port: int,
    run_id,
    operation: str,
):
    """Отправляет команду от предыдущего владельца исследования."""
    tls_credentials = grpc.ssl_channel_credentials(
        root_certificates=credentials.ca_certificate,
    )

    token = credentials.worker_token(
        worker_id=FIRST_WORKER_ID,
    )

    metadata = (
        (
            "authorization",
            f"Bearer {token}",
        ),
    )

    command_context = ai_execution_pb2.ResearchFinalizationContext(
        worker_id=FIRST_WORKER_ID,
        run_id=str(run_id),
        tenant_id=str(TENANT_ID),
        fence=1,
        finalization_request_id=str(uuid4()),
    )

    async with grpc.aio.secure_channel(
        f"127.0.0.1:{grpc_port}",
        tls_credentials,
    ) as channel:
        async with asyncio.timeout(5):
            await channel.channel_ready()

        stub = ai_execution_pb2_grpc.AIExecutionServiceStub(
            channel,
        )

        match operation:
            case "complete":
                response = await stub.CompleteResearch(
                    ai_execution_pb2.CompleteResearchRequest(
                        context=command_context,
                        result_kind=ai_service_pb2.FULL,
                        result_json=('{"answer":"Stale worker result"}'),
                        result_schema_version=1,
                    ),
                    metadata=metadata,
                    timeout=5,
                )

            case "fail":
                response = await stub.FailResearch(
                    ai_execution_pb2.FailResearchRequest(
                        context=command_context,
                        error_code="internal_error",
                    ),
                    metadata=metadata,
                    timeout=5,
                )

            case _:
                raise ValueError(
                    f"Unsupported operation: {operation}",
                )

    return response.result


@pytest.mark.parametrize(
    "stale_operation",
    [
        None,
        "complete",
        "fail",
    ],
    ids=[
        "recovery",
        "stale-complete",
        "stale-fail",
    ],
)
async def test_worker_recovers_after_crash(
    finalization_database,
    finalization_server,
    service_credentials,
    tmp_path,
    stale_operation,
):
    """Восстанавливает исследование после аварийного завершения Worker."""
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

    # Первый Worker получает исследование.
    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker-01",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
        worker_id=FIRST_WORKER_ID,
    ) as first_worker:
        first_context = await first_worker.wait_pipeline_started()

        assert first_context["run_id"] == str(run_id)

        assert first_context["worker_id"] == FIRST_WORKER_ID

        assert first_context["attempt"] == 1

        assert first_context["fence"] == 1

        running = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert running["run"]["status"] == "running"

        assert running["lease"] is not None

        assert running["lease"]["worker_id"] == FIRST_WORKER_ID

        assert running["lease"]["fence"] == 1

        # Аварийное завершение без освобождения Lease.
        returncode = await first_worker.kill()

        assert returncode == -signal.SIGKILL

    crashed = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert crashed["run"]["status"] == "running"

    assert crashed["run"]["attempt"] == 1

    assert crashed["run"]["fence"] == 1

    assert crashed["result"] is None

    assert crashed["lease"] is not None

    # Используем существующий тестовый helper вместо
    # реального ожидания полного срока действия Lease.
    await expire_lease(
        connection,
        run_id,
    )

    # Второй Worker получает то же исследование через Claim RPC.
    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker-02",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
        worker_id=SECOND_WORKER_ID,
    ) as second_worker:
        second_context = await second_worker.wait_pipeline_started()

        assert second_context["run_id"] == str(run_id)

        assert second_context["worker_id"] == SECOND_WORKER_ID

        assert second_context["tenant_id"] == first_context["tenant_id"]

        assert second_context["query"] == first_context["query"]

        assert second_context["attempt"] == 2

        assert second_context["fence"] == 2

        reclaimed = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert_reclaimed_state(
            before=before,
            reclaimed=reclaimed,
        )

        if stale_operation is not None:
            rejection = await send_stale_finalization(
                credentials=service_credentials,
                grpc_port=finalization_server.bound_port,
                run_id=run_id,
                operation=stale_operation,
            )

            assert rejection.status == (ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST)

            assert rejection.fence == 1

            assert not rejection.HasField("run_status")

            assert not rejection.HasField("finalized_at")

            assert not rejection.HasField("event_seq")

            after_rejection = await read_research_state(
                connection,
                run_id=run_id,
            )

            assert_reclaimed_state(
                before=before,
                reclaimed=after_rejection,
            )

            assert after_rejection["run"]["event_seq"] == reclaimed["run"]["event_seq"]

            assert after_rejection["events"] == reclaimed["events"]

        # Только актуальный владелец может завершить исследование.
        second_worker.release_pipeline()

        after = await wait_research_state(
            connection=connection,
            run_id=run_id,
            worker=second_worker,
            predicate=lambda state: state["run"]["status"] == "succeeded",
        )

        assert_recovered_terminal_state(
            before=before,
            after=after,
        )

        await second_worker.wait_log_event(
            "research_finalization_applied",
        )

        second_worker.request_shutdown()

        report = await second_worker.wait_shutdown()

        assert_worker_report(report)

        assert report["worker_id"] == SECOND_WORKER_ID
