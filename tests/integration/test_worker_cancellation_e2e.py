import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_hex
from uuid import UUID, uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
    ai_service_pb2,
    ai_service_pb2_grpc,
)

from src.infrastructure.postgres.runtime_role import PostgresRuntimeRole
from tests.helpers.execution import set_role_password
from tests.helpers.finalization import read_research_state
from tests.helpers.postgres_migrations import postgres_config
from tests.helpers.postgres_security import configure_maintenance_security
from tests.helpers.research_lifecycle import (
    assert_cancelled_research,
    wait_for_research_status,
)
from tests.helpers.sweeper_subprocess import (
    SweeperProcess,
    start_sweeper_process,
)
from tests.helpers.worker_subprocess import start_worker_process
from tests.integration import test_finalization_grpc_e2e as fixtures
from tests.integration.test_scheduler_repository import seed_tenant
from tests.integration.test_transactional_reclaim import expire_lease
from tests.integration.test_worker_execution_e2e import assert_worker_report

finalization_database = fixtures.finalization_database

finalization_server = fixtures.finalization_server

finalization_channel = fixtures.finalization_channel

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

USER_ID = 408

WORKER_ID = "worker-01"


PROJECT_ROOT = Path(__file__).resolve().parents[2]


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture
def cancellation_enabled() -> bool:
    """Включает защищённый Cancellation API."""
    return True


@pytest.fixture
def backend_stub(finalization_channel):
    """Создаёт клиент публичного AI Service API."""
    return ai_service_pb2_grpc.AIServiceStub(
        finalization_channel,
    )


@pytest.fixture
def execution_stub(finalization_channel):
    """Создаёт клиент внутреннего Execution API."""
    return ai_execution_pb2_grpc.AIExecutionServiceStub(
        finalization_channel,
    )


@pytest_asyncio.fixture
async def maintenance_credentials(
    finalization_database,
):
    """Устанавливает защищённые credentials Maintenance Role."""
    database, connection, _ = finalization_database

    await configure_maintenance_security(
        connection,
    )

    password = token_hex(32)

    await set_role_password(
        connection,
        role=PostgresRuntimeRole.MAINTENANCE,
        password=password,
    )

    try:
        yield database, password

    finally:
        await set_role_password(
            connection,
            role=PostgresRuntimeRole.MAINTENANCE,
            password=None,
        )


# ============================================================
# Authentication helpers
# ============================================================


def backend_metadata(
    credentials,
    *,
    tenant_id: int = TENANT_ID,
    user_id: int = USER_ID,
) -> tuple[tuple[str, str], ...]:
    """Формирует Service Token Backend с подтверждённой identity."""
    token = credentials.backend_token(
        tenant_id=str(tenant_id),
        user_id=str(user_id),
    )

    return (
        (
            "authorization",
            f"Bearer {token}",
        ),
    )


def worker_metadata(
    credentials,
) -> tuple[tuple[str, str], ...]:
    """Формирует Service Token авторизованного Worker."""
    token = credentials.worker_token(
        worker_id=WORKER_ID,
    )

    return (
        (
            "authorization",
            f"Bearer {token}",
        ),
    )


async def request_cancellation(
    *,
    stub,
    credentials,
    run_id: UUID,
    tenant_id: int = TENANT_ID,
    user_id: int = USER_ID,
):
    """Выполняет настоящий защищённый CancelRun RPC."""
    request = ai_service_pb2.CancelRunRequest(
        run_id=str(run_id),
        tenant_id=str(tenant_id),
        user_id=str(user_id),
    )

    return await stub.CancelRun(
        request,
        metadata=backend_metadata(
            credentials,
            tenant_id=tenant_id,
            user_id=user_id,
        ),
        timeout=5,
    )


# ============================================================
# Sweeper helpers
# ============================================================


def build_sweeper_environment(
    *,
    database: str,
    password: str,
) -> dict[str, str]:
    """Создаёт полностью изолированную конфигурацию Sweeper."""
    config = postgres_config()

    return {
        "APP_ENV": "testing",
        "APP_ROLE": "sweeper",
        "POSTGRES_HOST": config["host"],
        "POSTGRES_PORT": str(config["port"]),
        "POSTGRES_DB": database,
        "POSTGRES_USER": config["user"],
        "POSTGRES_PASSWORD": config["password"],
        "POSTGRES_ECHO": "false",
        "POSTGRES_RUNTIME_ENABLED": "true",
        "POSTGRES_MAINTENANCE_PASSWORD": password,
        "POSTGRES_MAINTENANCE_POOL_SIZE": "2",
        "POSTGRES_MAINTENANCE_MAX_OVERFLOW": "0",
        "POSTGRES_DURABLE_ADMISSION_ENABLED": "false",
        "POSTGRES_EXECUTION_ENABLED": "false",
        "POSTGRES_CLAIM_ENABLED": "false",
        "POSTGRES_FINALIZATION_ENABLED": "false",
        "POSTGRES_CANCELLATION_ENABLED": "false",
        "SERVICE_AUTH_ENABLED": "false",
        "GRPC_TLS_ENABLED": "false",
        "LLM_ENABLED": "false",
        "GRAPH_ENABLED": "false",
        "ANALYTICS_CLIENT_ENABLED": "false",
        "LANGSMITH_TRACING": "false",
        "OTEL_ENABLED": "false",
        "LOG_JSON": "true",
        "LOG_OUTPUT": "stdout",
        "LOG_LEVEL": "INFO",
        "WORKER_MAX_ATTEMPTS": "3",
        "SWEEPER_INTERVAL_SECONDS": "0.1",
        "SWEEPER_BATCH_SIZE": "10",
        "SWEEPER_SHUTDOWN_GRACE_SECONDS": "10",
        "SWEEPER_LEADERSHIP_ENABLED": "false",
    }


@asynccontextmanager
async def open_sweeper(
    *,
    database: str,
    password: str,
    directory: Path,
) -> AsyncIterator[SweeperProcess]:
    """Запускает защищённый Sweeper и гарантирует его остановку."""
    sweeper = await start_sweeper_process(
        project_root=PROJECT_ROOT,
        log_path=directory / "sweeper.log",
        environment=build_sweeper_environment(
            database=database,
            password=password,
        ),
    )

    try:
        await sweeper.wait_log_event(
            "sweeper_service_started",
        )

        sweeper.ensure_running()

        yield sweeper

    finally:
        await sweeper.close()


async def assert_sweeper_shutdown(
    sweeper: SweeperProcess,
) -> None:
    """Проверяет штатное завершение Sweeper Process."""
    returncode = await sweeper.terminate()

    assert returncode == 0, sweeper.read_logs()

    await sweeper.wait_log_event(
        "maintenance_runtime_stopped",
    )

    await sweeper.wait_log_event(
        "sweeper_service_stopped",
    )


# ============================================================
# Cancellation: ACCEPTED
# ============================================================


async def test_cancel_accepted_research_over_grpc(
    finalization_database,
    maintenance_credentials,
    backend_stub,
    execution_stub,
    service_credentials,
    tmp_path,
):
    """Проверяет отмену ACCEPTED через gRPC и отдельный Sweeper."""
    _, connection, _ = finalization_database

    database, maintenance_password = maintenance_credentials

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert before["run"]["status"] == "accepted"

    response = await request_cancellation(
        stub=backend_stub,
        credentials=service_credentials,
        run_id=run_id,
    )

    assert response.status == ai_service_pb2.ACCEPTED
    assert response.cancel_requested is True

    requested = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert requested["run"]["cancel_requested"] is True

    assert requested["lease"] is None

    assert requested["tenant"] == before["tenant"]

    assert requested["shard"] == before["shard"]

    # Проверяем, что отменённое исследование
    # больше нельзя назначить Worker.
    claim = await execution_stub.ClaimResearch(
        ai_execution_pb2.ClaimResearchRequest(
            worker_id=WORKER_ID,
            claim_request_id=str(uuid4()),
            max_n=1,
            wait_ms=0,
        ),
        metadata=worker_metadata(
            service_credentials,
        ),
        timeout=5,
    )

    assert claim.finalized
    assert len(claim.assignments) == 0

    # Повторный запрос до терминального перехода
    # не должен создавать дополнительные события.
    duplicate = await request_cancellation(
        stub=backend_stub,
        credentials=service_credentials,
        run_id=run_id,
    )

    assert duplicate == response

    duplicate_state = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert duplicate_state == requested

    async with open_sweeper(
        database=database,
        password=maintenance_password,
        directory=tmp_path / "sweeper",
    ) as sweeper:
        after = await wait_for_research_status(
            connection,
            run_id=run_id,
            expected_statuses={"cancelled"},
        )

        assert_cancelled_research(
            before=before,
            after=after,
        )

        assert after["run"]["attempt"] == 0
        assert after["run"]["fence"] == 0

        # Повторная отмена терминального исследования.
        terminal_response = await request_cancellation(
            stub=backend_stub,
            credentials=service_credentials,
            run_id=run_id,
        )

        assert terminal_response.status == ai_service_pb2.CANCELLED

        assert terminal_response.cancel_requested is True

        repeated_state = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert repeated_state == after

        await assert_sweeper_shutdown(
            sweeper,
        )


# ============================================================
# Cancellation: RUNNING
# ============================================================


async def test_worker_stops_research_after_grpc_cancellation(
    finalization_database,
    finalization_server,
    maintenance_credentials,
    backend_stub,
    execution_stub,
    service_credentials,
    tmp_path,
):
    """Проверяет полный цикл отмены выполняемого исследования."""
    _, connection, _ = finalization_database

    database, maintenance_password = maintenance_credentials

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    async with start_worker_process(
        credentials=service_credentials,
        directory=tmp_path / "worker",
        grpc_port=finalization_server.bound_port,
        run_id=run_id,
        mode="success",
    ) as worker:
        context = await worker.wait_pipeline_started()

        assert context["run_id"] == str(run_id)

        assert context["worker_id"] == WORKER_ID

        assert context["attempt"] == 1

        assert context["fence"] == 1

        before = await read_research_state(
            connection,
            run_id=run_id,
        )

        assert before["run"]["status"] == "running"

        assert before["lease"] is not None

        response = await request_cancellation(
            stub=backend_stub,
            credentials=service_credentials,
            run_id=run_id,
        )

        assert response.status == ai_service_pb2.RUNNING

        assert response.cancel_requested is True

        # Worker обязан получить отмену через Heartbeat.
        # Pipeline вручную не освобождаем.
        await worker.wait_log_event(
            "research_task_cancellation_requested",
        )

        await worker.wait_log_event(
            "research_execution_cancelled",
        )

        await worker.wait_log_event(
            "research_task_cancelled",
        )

        logs = worker.read_logs()

        assert "cancel_requested" in logs

        worker.ensure_running()

        cancelled_locally = await read_research_state(
            connection,
            run_id=run_id,
        )

        # Локальная отмена Pipeline ещё не является
        # терминальным переходом PostgreSQL.
        assert cancelled_locally["run"]["status"] == "running"

        assert cancelled_locally["run"]["cancel_requested"] is True

        assert cancelled_locally["result"] is None

        assert cancelled_locally["lease"] is not None

        assert cancelled_locally["tenant"] == before["tenant"]

        assert cancelled_locally["shard"] == before["shard"]

        worker.request_shutdown()

        report = await worker.wait_shutdown()

        assert_worker_report(
            report,
        )

        # Ускоряем тестовое истечение Lease, чтобы
        # не ожидать production lease duration.
        await expire_lease(
            connection,
            run_id,
        )

        async with open_sweeper(
            database=database,
            password=maintenance_password,
            directory=tmp_path / "sweeper",
        ) as sweeper:
            after = await wait_for_research_status(
                connection,
                run_id=run_id,
                expected_statuses={"cancelled"},
            )

            assert_cancelled_research(
                before=before,
                after=after,
            )

            assert after["run"]["attempt"] == 1

            assert after["run"]["fence"] == 1

            # Имитируем запоздалую попытку финализации
            # старого поколения Worker.
            late_request = ai_execution_pb2.CompleteResearchRequest(
                context=ai_execution_pb2.ResearchFinalizationContext(
                    worker_id=WORKER_ID,
                    run_id=str(run_id),
                    tenant_id=str(TENANT_ID),
                    fence=1,
                    finalization_request_id=str(uuid4()),
                ),
                result_kind=ai_service_pb2.FULL,
                result_json='{"answer":"Late worker result"}',
                result_schema_version=1,
            )

            late_response = await execution_stub.CompleteResearch(
                late_request,
                metadata=worker_metadata(
                    service_credentials,
                ),
                timeout=5,
            )

            assert late_response.HasField("result")

            assert late_response.result.status == (
                ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST
            )

            final_state = await read_research_state(
                connection,
                run_id=run_id,
            )

            assert final_state == after

            await assert_sweeper_shutdown(
                sweeper,
            )


# ============================================================
# Cancellation: security
# ============================================================


async def test_grpc_cancellation_rejects_foreign_identity(
    finalization_database,
    backend_stub,
    service_credentials,
):
    """Запрещает отмену чужого исследования через публичный API."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    for tenant_id, user_id in (
        (TENANT_ID + 1, USER_ID),
        (TENANT_ID, USER_ID + 1),
    ):
        with pytest.raises(grpc.aio.AioRpcError) as captured:
            await request_cancellation(
                stub=backend_stub,
                credentials=service_credentials,
                run_id=run_id,
                tenant_id=tenant_id,
                user_id=user_id,
            )

        assert captured.value.code() == grpc.StatusCode.NOT_FOUND

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before

    assert after["run"]["cancel_requested"] is False


# ============================================================
# Sweeper process lifecycle
# ============================================================


async def test_sweeper_process_starts_and_stops(
    maintenance_credentials,
    tmp_path,
):
    """Проверяет запуск и штатную остановку настоящего Sweeper."""
    database, password = maintenance_credentials

    async with open_sweeper(
        database=database,
        password=password,
        directory=tmp_path / "sweeper",
    ) as sweeper:
        await sweeper.wait_log_event(
            "maintenance_runtime_started",
        )

        sweeper.ensure_running()

        await assert_sweeper_shutdown(
            sweeper,
        )


async def test_sweeper_process_rejects_disabled_security_guard(
    finalization_database,
    maintenance_credentials,
    tmp_path,
):
    """Запрещает запуск Sweeper при отключённом Atomicity Guard."""
    _, connection, _ = finalization_database

    database, password = maintenance_credentials

    await connection.execute(
        """
        ALTER TABLE public.ai_maintenance_guard
        DISABLE TRIGGER ai_verify_maintenance_atomicity
        """,
    )

    sweeper = None

    try:
        sweeper = await start_sweeper_process(
            project_root=PROJECT_ROOT,
            log_path=tmp_path / "sweeper" / "sweeper.log",
            environment=build_sweeper_environment(
                database=database,
                password=password,
            ),
        )

        async with asyncio.timeout(15):
            returncode = await sweeper.process.wait()

        logs = sweeper.read_logs()

        assert returncode == 1, logs

        events = []

        for line in logs.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue

            if isinstance(event, dict):
                events.append(event)

        # Проверяем конкретное нарушение безопасности.
        assert any(
            event.get("event") == "maintenance_security_trigger_disabled"
            and event.get("error_code") == "MAINTENANCE_TRIGGER_DISABLED"
            and event.get("reason") == "ai_verify_maintenance_atomicity"
            for event in events
        ), logs

        # Проверяем отказ Runtime Security Verifier.
        assert any(
            event.get("event") == "maintenance_security_verification_failed"
            and event.get("error_code") == "MAINTENANCE_SECURITY_INVALID"
            for event in events
        ), logs

        # Проверяем причину завершения процесса.
        assert any(
            event.get("event") == "sweeper_service_failed"
            and event.get("error_type") == "PostgresRuntimeRoleError"
            for event in events
        ), logs

        # Sweeper не должен начинать обработку исследований.
        assert not any(
            event.get("event")
            in {
                "maintenance_runtime_started",
                "sweeper_service_started",
                "maintenance_batch_completed",
            }
            for event in events
        ), logs

    finally:
        try:
            if sweeper is not None:
                await sweeper.close()

        finally:
            await connection.execute(
                """
                ALTER TABLE public.ai_maintenance_guard
                ENABLE TRIGGER ai_verify_maintenance_atomicity
                """,
            )
