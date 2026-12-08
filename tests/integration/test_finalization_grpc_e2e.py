import asyncio
import os
from secrets import token_hex
from uuid import UUID, uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
    ai_service_pb2,
)

from src.core import settings
from src.core.lifespan import lifespan
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import set_role_password
from tests.helpers.finalization import (
    prepare_finalization_database,
    read_research_state,
)
from tests.helpers.service_authentication import (
    create_service_credentials,
)
from tests.integration.test_scheduler_repository import (
    seed_tenant,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_FINALIZATION_GRPC_E2E_TESTS") != "1",
        reason="Requires isolated PostgreSQL and TLS",
    ),
]


WORKER_ID = "worker-01"

TENANT_ID = 125


@pytest_asyncio.fixture
async def finalization_database(migration_database):
    """Подготавливает изолированную защищённую PostgreSQL."""
    async with prepare_finalization_database(
        migration_database,
    ) as (
        connection,
        claim_password,
        finalization_password,
    ):
        passwords = {
            PostgresRuntimeRole.CLAIM: claim_password,
            PostgresRuntimeRole.FINALIZATION: (finalization_password),
        }

        additional_roles = (
            PostgresRuntimeRole.API,
            PostgresRuntimeRole.EXECUTION,
        )

        configured_roles = []

        try:
            for role in additional_roles:
                password = token_hex(32)

                await set_role_password(
                    connection,
                    role=role,
                    password=password,
                )

                configured_roles.append(role)

                passwords[role] = password

            yield (
                migration_database,
                connection,
                passwords,
            )

        finally:
            for role in configured_roles:
                await set_role_password(
                    connection,
                    role=role,
                    password=None,
                )


@pytest.fixture
def service_credentials(tmp_path):
    """Создаёт временные TLS и сервисные credentials."""
    return create_service_credentials(
        tmp_path,
    )


@pytest_asyncio.fixture
async def finalization_server(
    finalization_database,
    service_credentials,
    execution_server_hooks,
    cancellation_enabled,
):
    """Запускает AI Service с полным Execution API."""
    database, _, passwords = finalization_database

    config = type(settings).model_validate(
        {
            **settings.model_dump(),
            **service_credentials.server_settings(),
            "APP_ENV": "testing",
            "APP_ROLE": "api",
            "POSTGRES_DB": database,
            "POSTGRES_RUNTIME_ENABLED": True,
            "POSTGRES_CLAIM_ENABLED": True,
            "POSTGRES_EXECUTION_ENABLED": True,
            "POSTGRES_FINALIZATION_ENABLED": True,
            "POSTGRES_DURABLE_ADMISSION_ENABLED": False,
            "POSTGRES_CANCELLATION_ENABLED": cancellation_enabled,
            "POSTGRES_API_PASSWORD": (passwords[PostgresRuntimeRole.API]),
            "POSTGRES_CLAIM_PASSWORD": (passwords[PostgresRuntimeRole.CLAIM]),
            "POSTGRES_EXECUTION_PASSWORD": (passwords[PostgresRuntimeRole.EXECUTION]),
            "POSTGRES_FINALIZATION_PASSWORD": (
                passwords[PostgresRuntimeRole.FINALIZATION]
            ),
            "POSTGRES_API_POOL_SIZE": 2,
            "POSTGRES_API_MAX_OVERFLOW": 0,
            "POSTGRES_CLAIM_POOL_SIZE": 2,
            "POSTGRES_CLAIM_MAX_OVERFLOW": 0,
            "POSTGRES_EXECUTION_POOL_SIZE": 2,
            "POSTGRES_EXECUTION_MAX_OVERFLOW": 0,
            "POSTGRES_FINALIZATION_POOL_SIZE": 2,
            "POSTGRES_FINALIZATION_MAX_OVERFLOW": 0,
            "GRPC_HOST": "127.0.0.1",
            "GRPC_PORT": 40094,
            "GRPC_REFLECTION_ENABLED": False,
        }
    )

    async with lifespan(config) as server:
        yield server


@pytest_asyncio.fixture
async def finalization_channel(
    finalization_server,
    service_credentials,
):
    """Создаёт защищённое TLS-подключение."""
    credentials = grpc.ssl_channel_credentials(
        root_certificates=service_credentials.ca_certificate,
    )

    async with grpc.aio.secure_channel(
        f"127.0.0.1:{finalization_server.bound_port}",
        credentials,
    ) as channel:
        async with asyncio.timeout(5):
            await channel.channel_ready()

        yield channel


@pytest.fixture
def stub(finalization_channel):
    """Создаёт клиент Execution API."""
    return ai_execution_pb2_grpc.AIExecutionServiceStub(
        finalization_channel,
    )


@pytest.fixture
def auth_metadata(service_credentials):
    """Создаёт Service Token авторизованного Worker."""
    return (
        (
            "authorization",
            f"Bearer {service_credentials.worker_token()}",
        ),
    )


@pytest_asyncio.fixture
async def assignment(
    finalization_database,
    stub,
    auth_metadata,
):
    """Создаёт и назначает исследование через реальный gRPC."""
    _, connection, _ = finalization_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    response = await stub.ClaimResearch(
        ai_execution_pb2.ClaimResearchRequest(
            worker_id=WORKER_ID,
            claim_request_id=str(uuid4()),
            max_n=1,
            wait_ms=0,
        ),
        metadata=auth_metadata,
        timeout=5,
    )

    assert response.finalized

    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == str(run_id)

    return assignment


@pytest.fixture
def command_context(assignment):
    """Создаёт identity назначенного исследования."""
    return ai_execution_pb2.ResearchFinalizationContext(
        worker_id=assignment.worker_id,
        run_id=assignment.run_id,
        tenant_id=assignment.tenant_id,
        fence=assignment.fence,
        finalization_request_id=str(uuid4()),
    )


@pytest.fixture
def complete_request(command_context):
    """Создаёт корректную команду CompleteResearch."""
    return ai_execution_pb2.CompleteResearchRequest(
        context=command_context,
        result_kind=ai_service_pb2.FULL,
        result_json='{"answer":"Research completed"}',
        result_schema_version=1,
        warnings=["PARTIAL_EVIDENCE"],
    )


@pytest.fixture
def fail_request(command_context):
    """Создаёт корректную команду FailResearch."""
    return ai_execution_pb2.FailResearchRequest(
        context=command_context,
        error_code="internal_error",
    )


async def test_complete_research_over_tls(
    finalization_database,
    stub,
    complete_request,
    auth_metadata,
):
    """Проверяет полную цепочку успешной финализации."""
    _, connection, _ = finalization_database

    run_id = UUID(
        complete_request.context.run_id,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    response = await stub.CompleteResearch(
        complete_request,
        metadata=auth_metadata,
        timeout=5,
    )

    assert response.result.status == (ai_execution_pb2.FINALIZATION_STATUS_APPLIED)

    assert response.result.run_status == (ai_service_pb2.SUCCEEDED)

    assert response.result.HasField("finalized_at")

    assert response.result.HasField("event_seq")

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after["run"]["status"] == "succeeded"

    assert after["lease"] is None

    assert after["result"] is not None

    assert after["result"]["result_schema_version"] == 1

    assert after["tenant"]["active_runs"] == (before["tenant"]["active_runs"] - 1)

    assert after["shard"]["active_runs"] == (before["shard"]["active_runs"] - 1)

    assert len(after["events"]) == (len(before["events"]) + 1)


async def test_fail_research_over_tls(
    finalization_database,
    stub,
    fail_request,
    auth_metadata,
):
    """Проверяет полную цепочку финализации с ошибкой."""
    _, connection, _ = finalization_database

    response = await stub.FailResearch(
        fail_request,
        metadata=auth_metadata,
        timeout=5,
    )

    assert response.result.status == (ai_execution_pb2.FINALIZATION_STATUS_APPLIED)

    assert response.result.run_status == (ai_service_pb2.FAILED)

    state = await read_research_state(
        connection,
        run_id=UUID(fail_request.context.run_id),
    )

    assert state["run"]["status"] == "failed"

    assert state["run"]["error_code"] == "internal_error"

    assert state["lease"] is None

    assert state["result"]["answer"] is None


async def test_finalization_replay_over_tls(
    finalization_database,
    stub,
    complete_request,
    auth_metadata,
):
    """Возвращает идентичный durable ответ повторного RPC."""
    _, connection, _ = finalization_database

    run_id = UUID(
        complete_request.context.run_id,
    )

    first = await stub.CompleteResearch(
        complete_request,
        metadata=auth_metadata,
        timeout=5,
    )

    before = await read_research_state(
        connection,
        run_id=run_id,
    )

    second = await stub.CompleteResearch(
        complete_request,
        metadata=auth_metadata,
        timeout=5,
    )

    assert first == second

    after = await read_research_state(
        connection,
        run_id=run_id,
    )

    assert after == before


async def test_finalization_rejects_changed_payload(
    stub,
    complete_request,
    auth_metadata,
):
    """Запрещает изменение payload существующей команды."""
    await stub.CompleteResearch(
        complete_request,
        metadata=auth_metadata,
        timeout=5,
    )

    complete_request.result_json = '{"answer":"Modified result"}'

    with pytest.raises(grpc.aio.AioRpcError) as captured:
        await stub.CompleteResearch(
            complete_request,
            metadata=auth_metadata,
            timeout=5,
        )

    assert captured.value.code() == (grpc.StatusCode.ALREADY_EXISTS)


async def test_finalization_rejects_stale_fence(
    stub,
    complete_request,
    auth_metadata,
):
    """Возвращает бизнес-отказ при несовпадении Fence."""
    complete_request.context.fence += 1

    response = await stub.CompleteResearch(
        complete_request,
        metadata=auth_metadata,
        timeout=5,
    )

    assert response.result.status == (ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST)

    assert not response.result.HasField("run_status")

    assert not response.result.HasField("finalized_at")

    assert not response.result.HasField("event_seq")


@pytest.mark.parametrize(
    "method",
    [
        "CompleteResearch",
        "FailResearch",
    ],
)
async def test_finalization_requires_authentication(
    stub,
    complete_request,
    fail_request,
    method,
):
    """Запрещает вызов финализации без Service Token."""
    command = complete_request if method == "CompleteResearch" else fail_request

    with pytest.raises(grpc.aio.AioRpcError) as captured:
        await getattr(stub, method)(
            command,
            timeout=5,
        )

    assert captured.value.code() == (grpc.StatusCode.UNAUTHENTICATED)


@pytest.mark.parametrize(
    "method",
    [
        "CompleteResearch",
        "FailResearch",
    ],
)
async def test_finalization_rejects_foreign_worker(
    stub,
    auth_metadata,
    complete_request,
    fail_request,
    method,
):
    """Запрещает подмену Worker ID внутри protobuf-контекста."""
    command = complete_request if method == "CompleteResearch" else fail_request

    command.context.worker_id = "worker-foreign"

    with pytest.raises(grpc.aio.AioRpcError) as captured:
        await getattr(stub, method)(
            command,
            metadata=auth_metadata,
            timeout=5,
        )

    assert captured.value.code() == (grpc.StatusCode.PERMISSION_DENIED)


async def test_finalization_rejects_backend(
    stub,
    complete_request,
    service_credentials,
):
    """Запрещает Backend выполнять Worker Finalization."""
    metadata = (
        (
            "authorization",
            f"Bearer {service_credentials.backend_token()}",
        ),
    )

    with pytest.raises(grpc.aio.AioRpcError) as captured:
        await stub.CompleteResearch(
            complete_request,
            metadata=metadata,
            timeout=5,
        )

    assert captured.value.code() == (grpc.StatusCode.PERMISSION_DENIED)


async def test_finalization_rejects_plaintext(
    finalization_server,
    complete_request,
    auth_metadata,
):
    """Запрещает финализацию без защищённого TLS-канала."""
    async with grpc.aio.insecure_channel(
        f"127.0.0.1:{finalization_server.bound_port}",
    ) as channel:
        stub = ai_execution_pb2_grpc.AIExecutionServiceStub(
            channel,
        )

        with pytest.raises(grpc.aio.AioRpcError) as captured:
            await stub.CompleteResearch(
                complete_request,
                metadata=auth_metadata,
                timeout=5,
            )

        assert captured.value.code() == (grpc.StatusCode.UNAVAILABLE)


async def test_heartbeat_after_finalization_over_tls(
    stub,
    complete_request,
    assignment,
    auth_metadata,
):
    """Не позволяет Heartbeat восстановить терминальное владение."""
    await stub.CompleteResearch(
        complete_request,
        metadata=auth_metadata,
        timeout=5,
    )

    response = await stub.HeartbeatBatch(
        ai_execution_pb2.HeartbeatBatchRequest(
            worker_id=assignment.worker_id,
            items=[
                ai_execution_pb2.HeartbeatItem(
                    run_id=assignment.run_id,
                    tenant_id=assignment.tenant_id,
                    fence=assignment.fence,
                ),
            ],
        ),
        metadata=auth_metadata,
        timeout=5,
    )

    assert len(response.results) == 1

    assert response.results[0].status == (ai_execution_pb2.HEARTBEAT_STATUS_LEASE_LOST)

    assert not response.results[0].HasField("lease_until")
