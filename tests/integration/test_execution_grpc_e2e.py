import asyncio
import os
from uuid import UUID, uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_execution_pb2,
    ai_execution_pb2_grpc,
)
from grpc_health.v1 import (
    health_pb2,
    health_pb2_grpc,
)

from src.core import settings
from src.core.lifespan import lifespan
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)
from tests.helpers.execution import (
    prepare_execution_database,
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
        os.getenv("RUN_EXECUTION_GRPC_E2E_TESTS") != "1",
        reason="Requires isolated PostgreSQL and TLS",
    ),
]


WORKER_ID = "worker-01"

TENANT_ID = 125

EXECUTION_SERVICE_NAME = "ai.v1.AIExecutionService"


@pytest_asyncio.fixture
async def execution_database(
    migration_database,
):
    """Подготавливает защищённую БД для Execution API."""
    async with prepare_execution_database(
        migration_database,
        roles=(
            PostgresRuntimeRole.API,
            PostgresRuntimeRole.CLAIM,
            PostgresRuntimeRole.EXECUTION,
        ),
    ) as (connection, passwords):
        yield (
            migration_database,
            connection,
            passwords,
        )


@pytest.fixture
def service_credentials(tmp_path):
    """Создаёт временные TLS и Service Token credentials."""
    return create_service_credentials(
        tmp_path,
    )


@pytest_asyncio.fixture
async def execution_server(
    execution_database,
    service_credentials,
):
    """Запускает полноценный AI Service с Execution API."""
    database, _, passwords = execution_database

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
            "POSTGRES_DURABLE_ADMISSION_ENABLED": False,
            "POSTGRES_API_PASSWORD": passwords[PostgresRuntimeRole.API],
            "POSTGRES_CLAIM_PASSWORD": passwords[PostgresRuntimeRole.CLAIM],
            "POSTGRES_EXECUTION_PASSWORD": passwords[PostgresRuntimeRole.EXECUTION],
            "POSTGRES_API_POOL_SIZE": 2,
            "POSTGRES_API_MAX_OVERFLOW": 0,
            "POSTGRES_CLAIM_POOL_SIZE": 2,
            "POSTGRES_CLAIM_MAX_OVERFLOW": 0,
            "POSTGRES_EXECUTION_POOL_SIZE": 2,
            "POSTGRES_EXECUTION_MAX_OVERFLOW": 0,
            "GRPC_HOST": "127.0.0.1",
            "GRPC_PORT": 40093,
            "GRPC_REFLECTION_ENABLED": False,
        }
    )

    async with lifespan(config) as server:
        yield server


@pytest_asyncio.fixture
async def execution_channel(
    execution_server,
    service_credentials,
):
    """Создаёт TLS-подключение к внутреннему Execution API."""
    credentials = grpc.ssl_channel_credentials(
        root_certificates=(service_credentials.ca_certificate),
    )

    async with grpc.aio.secure_channel(
        f"127.0.0.1:{execution_server.bound_port}",
        credentials,
    ) as channel:
        await asyncio.wait_for(
            channel.channel_ready(),
            timeout=5,
        )

        yield channel


@pytest.fixture
def execution_stub(execution_channel):
    """Создаёт gRPC-клиент внутреннего Execution API."""
    return ai_execution_pb2_grpc.AIExecutionServiceStub(
        execution_channel,
    )


@pytest.fixture
def auth_metadata(service_credentials):
    """Формирует авторизацию от имени AI Worker."""
    return (
        (
            "authorization",
            f"Bearer {service_credentials.worker_token()}",
        ),
    )


def build_claim_request(
    *,
    worker_id: str = WORKER_ID,
    max_n: int = 1,
):
    """Создаёт запрос назначения исследования."""
    return ai_execution_pb2.ClaimResearchRequest(
        worker_id=worker_id,
        claim_request_id=str(uuid4()),
        max_n=max_n,
        wait_ms=0,
    )


def build_heartbeat_request(
    assignment,
    *,
    fence: int | None = None,
):
    """Создаёт запрос продления Worker Lease."""
    return ai_execution_pb2.HeartbeatBatchRequest(
        worker_id=assignment.worker_id,
        items=[
            ai_execution_pb2.HeartbeatItem(
                run_id=assignment.run_id,
                tenant_id=assignment.tenant_id,
                fence=(assignment.fence if fence is None else fence),
            ),
        ],
    )


async def test_execution_api_health(
    execution_channel,
):
    """Проверяет готовность внутреннего Execution API."""
    stub = health_pb2_grpc.HealthStub(
        execution_channel,
    )

    response = await stub.Check(
        health_pb2.HealthCheckRequest(
            service=EXECUTION_SERVICE_NAME,
        ),
        timeout=5,
    )

    assert response.status == (health_pb2.HealthCheckResponse.SERVING)


async def test_execution_claim_over_tls(
    execution_database,
    execution_stub,
    auth_metadata,
):
    """Назначает исследование через защищённый Execution API."""
    _, connection, _ = execution_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    response = await execution_stub.ClaimResearch(
        build_claim_request(),
        metadata=auth_metadata,
        timeout=5,
    )

    assert response.finalized

    assert len(response.assignments) == 1

    assert len(response.execution_contexts) == 1

    assignment = response.assignments[0]

    context = response.execution_contexts[0]

    assert assignment.run_id == str(run_id)

    assert assignment.tenant_id == str(TENANT_ID)

    assert assignment.worker_id == WORKER_ID

    assert assignment.attempt == 1

    assert assignment.fence == 1

    assert context.run_id == assignment.run_id

    assert context.worker_id == WORKER_ID

    assert context.fence == assignment.fence

    assert context.query

    run = await connection.fetchrow(
        """
        SELECT status, attempt, fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert run is not None

    assert run["status"] == "running"

    assert run["attempt"] == assignment.attempt

    assert run["fence"] == assignment.fence


async def test_execution_claim_is_idempotent(
    execution_database,
    execution_stub,
    auth_metadata,
):
    """Повторно возвращает ранее назначенное исследование."""
    _, connection, _ = execution_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    request = build_claim_request()

    first = await execution_stub.ClaimResearch(
        request,
        metadata=auth_metadata,
        timeout=5,
    )

    second = await execution_stub.ClaimResearch(
        request,
        metadata=auth_metadata,
        timeout=5,
    )

    assert first.finalized

    assert second.finalized

    assert len(first.assignments) == 1

    assert len(second.assignments) == 1

    first_assignment = first.assignments[0]

    second_assignment = second.assignments[0]

    assert first_assignment.run_id == str(run_id)

    assert first_assignment.run_id == second_assignment.run_id

    assert first_assignment.attempt == second_assignment.attempt

    assert first_assignment.fence == second_assignment.fence

    run = await connection.fetchrow(
        """
        SELECT attempt, fence
        FROM public.ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert run is not None

    assert run["attempt"] == 1

    assert run["fence"] == 1


@pytest_asyncio.fixture
async def execution_assignment(
    execution_database,
    execution_stub,
    auth_metadata,
):
    """Назначает исследование через настоящий Execution API."""
    _, connection, _ = execution_database

    run_id = await seed_tenant(
        connection,
        tenant_id=TENANT_ID,
    )

    response = await execution_stub.ClaimResearch(
        build_claim_request(),
        metadata=auth_metadata,
        timeout=5,
    )

    assert response.finalized

    assert len(response.assignments) == 1

    assignment = response.assignments[0]

    assert assignment.run_id == str(run_id)

    return assignment


async def test_execution_heartbeat_extends_lease(
    execution_database,
    execution_stub,
    execution_assignment,
    auth_metadata,
):
    """Продлевает Worker Lease через защищённый gRPC API."""
    _, connection, _ = execution_database

    assignment = execution_assignment

    run_id = UUID(assignment.run_id)

    before = await connection.fetchrow(
        """
        SELECT lease_until, heartbeat_at
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert before is not None

    response = await execution_stub.HeartbeatBatch(
        build_heartbeat_request(assignment),
        metadata=auth_metadata,
        timeout=5,
    )

    assert len(response.results) == 1

    result = response.results[0]

    assert result.status == (ai_execution_pb2.HEARTBEAT_STATUS_EXTENDED)

    assert result.run_id == assignment.run_id

    assert result.fence == assignment.fence

    assert result.HasField("lease_until")

    after = await connection.fetchrow(
        """
        SELECT lease_until, heartbeat_at
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert after is not None

    assert after["lease_until"] >= before["lease_until"]

    assert after["heartbeat_at"] >= before["heartbeat_at"]

    assert after["lease_until"] == (
        result.lease_until.ToDatetime(
            tzinfo=after["lease_until"].tzinfo,
        )
    )


async def test_execution_heartbeat_rejects_invalid_fence(
    execution_database,
    execution_stub,
    execution_assignment,
    auth_metadata,
):
    """Запрещает продление Lease с неправильным Fence."""
    _, connection, _ = execution_database

    assignment = execution_assignment

    run_id = UUID(assignment.run_id)

    before = await connection.fetchrow(
        """
        SELECT lease_until, heartbeat_at
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    response = await execution_stub.HeartbeatBatch(
        build_heartbeat_request(
            assignment,
            fence=assignment.fence + 1,
        ),
        metadata=auth_metadata,
        timeout=5,
    )

    assert len(response.results) == 1

    result = response.results[0]

    assert result.status == (ai_execution_pb2.HEARTBEAT_STATUS_LEASE_LOST)

    assert not result.HasField("lease_until")

    after = await connection.fetchrow(
        """
        SELECT lease_until, heartbeat_at
        FROM public.ai_run_leases
        WHERE run_id = $1
        """,
        run_id,
    )

    assert after == before


async def test_execution_requires_service_token(
    execution_stub,
):
    """Запрещает выполнение RPC без Service Token."""
    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await execution_stub.ClaimResearch(
            build_claim_request(),
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.UNAUTHENTICATED)


async def test_execution_rejects_invalid_token(
    execution_stub,
):
    """Отклоняет запрос с недействительным Service Token."""
    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await execution_stub.ClaimResearch(
            build_claim_request(),
            metadata=(
                (
                    "authorization",
                    "Bearer invalid-token",
                ),
            ),
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.UNAUTHENTICATED)


async def test_execution_rejects_backend_identity(
    execution_stub,
    service_credentials,
):
    """Запрещает Backend Service использовать Worker API."""
    token = service_credentials.backend_token()

    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await execution_stub.ClaimResearch(
            build_claim_request(),
            metadata=(
                (
                    "authorization",
                    f"Bearer {token}",
                ),
            ),
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.PERMISSION_DENIED)


async def test_execution_rejects_foreign_worker(
    execution_stub,
    auth_metadata,
):
    """Запрещает подменять аутентифицированную Worker Identity."""
    with pytest.raises(
        grpc.aio.AioRpcError,
    ) as exc:
        await execution_stub.ClaimResearch(
            build_claim_request(
                worker_id="worker-foreign",
            ),
            metadata=auth_metadata,
            timeout=5,
        )

    assert exc.value.code() == (grpc.StatusCode.PERMISSION_DENIED)


async def test_execution_rejects_plaintext(
    execution_server,
    auth_metadata,
):
    """Запрещает незашифрованное подключение к Execution API."""
    async with grpc.aio.insecure_channel(
        f"127.0.0.1:{execution_server.bound_port}",
    ) as channel:
        stub = ai_execution_pb2_grpc.AIExecutionServiceStub(
            channel,
        )

        with pytest.raises(
            grpc.aio.AioRpcError,
        ) as exc:
            await stub.ClaimResearch(
                build_claim_request(),
                metadata=auth_metadata,
                timeout=5,
            )

        assert exc.value.code() == (grpc.StatusCode.UNAVAILABLE)
