import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import grpc
import pytest
import pytest_asyncio
from ai.v1 import (
    ai_service_pb2,
    ai_service_pb2_grpc,
)

from src.application.schemas import (
    AnswerDTO,
    CancelRunResponseDTO,
    GetRunResponseDTO,
    RunEventDTO,
    StartResearchResponseDTO,
    UsageDTO,
    WatchRunDTO,
)
from src.core import settings
from src.domain.research.enums import (
    ResearchStatus,
    ResultKind,
)
from src.presentation.grpc.server import GrpcServer
from src.presentation.grpc.servicers import AIService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.security,
    pytest.mark.asyncio,
]


TENANT_ID = "125"
USER_ID = "408"

MAX_RECEIVE_BYTES = 512
MAX_SEND_BYTES = 512


class FakeWatchRun:
    """Контролируемый WatchRun для security-тестов."""

    def __init__(self) -> None:
        self.calls: list[WatchRunDTO] = []

    async def execute(
        self,
        request: WatchRunDTO,
    ) -> AsyncGenerator[RunEventDTO, None]:  # noqa: UP043
        """Возвращает безопасное тестовое событие."""
        self.calls.append(request)

        yield RunEventDTO(
            run_id=request.run_id,
            seq=request.after_seq + 1,
            event_type="test_event",
            payload_json="{}",
            created_at=datetime.now(UTC),
        )


@pytest.fixture
def use_cases():
    """Создаёт независимые тестовые Application Use Cases."""
    run_id = uuid4()

    start_research = AsyncMock()

    start_research.execute.return_value = StartResearchResponseDTO(
        run_id=run_id,
        status=ResearchStatus.ACCEPTED,
    )

    get_run = AsyncMock()

    get_run.execute.return_value = GetRunResponseDTO(
        run_id=run_id,
        status=ResearchStatus.RUNNING,
        deadline_at=(datetime.now(UTC) + timedelta(seconds=120)),
    )

    cancel_run = AsyncMock()

    cancel_run.execute.return_value = CancelRunResponseDTO(
        status=ResearchStatus.RUNNING,
        cancel_requested=True,
    )

    watch_run = FakeWatchRun()

    return SimpleNamespace(
        run_id=run_id,
        start_research=start_research,
        get_run=get_run,
        cancel_run=cancel_run,
        watch_run=watch_run,
    )


@pytest_asyncio.fixture
async def channel(use_cases):
    """Запускает настоящий gRPC Server с ограничением сообщений."""
    config = settings.model_copy(
        update={
            "GRPC_REFLECTION_ENABLED": False,
            "GRPC_LOGGING_INTERCEPTOR_ENABLED": True,
            "GRPC_MAX_SEND_MESSAGE_LENGTH": MAX_SEND_BYTES,
            "GRPC_MAX_RECEIVE_MESSAGE_LENGTH": MAX_RECEIVE_BYTES,
        },
    )

    servicer = AIService(
        start_research=use_cases.start_research,
        get_run=use_cases.get_run,
        cancel_run=use_cases.cancel_run,
        watch_run=use_cases.watch_run,
    )

    server = GrpcServer(
        servicer,
        config=config,
        readiness_probe=AsyncMock(
            return_value=True,
        ),
        address="127.0.0.1:0",
    )

    await server.start()

    try:
        async with grpc.aio.insecure_channel(
            f"127.0.0.1:{server.bound_port}",
            options=[
                (
                    "grpc.max_send_message_length",
                    1024 * 1024,
                ),
                (
                    "grpc.max_receive_message_length",
                    1024 * 1024,
                ),
            ],
        ) as client_channel:
            await asyncio.wait_for(
                client_channel.channel_ready(),
                timeout=3,
            )

            yield client_channel

    finally:
        await server.stop()


def create_request(
    method_name: str,
    *,
    tenant_id: str = TENANT_ID,
    user_id: str = USER_ID,
    run_id=None,
):
    """Создаёт запрос соответствующего RPC."""
    if method_name == "StartResearch":
        return ai_service_pb2.StartResearchRequest(
            request_id=str(uuid4()),
            tenant_id=tenant_id,
            user_id=user_id,
            query="Analyze Spotify",
        )

    message_class = getattr(
        ai_service_pb2,
        f"{method_name}Request",
    )

    return message_class(
        run_id=str(run_id or uuid4()),
        tenant_id=tenant_id,
        user_id=user_id,
    )


async def execute_rpc(
    stub,
    method_name,
    request,
    *,
    metadata=(),
):
    """Выполняет unary или streaming RPC."""
    method = getattr(
        stub,
        method_name,
    )

    if method_name == "WatchRun":
        call = method(
            request,
            timeout=2,
            metadata=metadata,
        )

        try:
            return [event async for event in call]

        finally:
            call.cancel()

    return await method(
        request,
        timeout=2,
        metadata=metadata,
    )


def assert_no_use_case_called(use_cases):
    """Проверяет отклонение запроса до Application Layer."""
    use_cases.start_research.execute.assert_not_awaited()

    use_cases.get_run.execute.assert_not_awaited()

    use_cases.cancel_run.execute.assert_not_awaited()

    assert not use_cases.watch_run.calls


@pytest.mark.parametrize(
    "method_name",
    [
        "StartResearch",
        "GetRun",
        "CancelRun",
        "WatchRun",
    ],
)
@pytest.mark.parametrize(
    ("tenant_id", "user_id", "invalid_field"),
    [
        ("", "408", "tenant_id"),
        ("125", "", "user_id"),
        ("0", "408", "tenant_id"),
        ("125", "0", "user_id"),
        ("-1", "408", "tenant_id"),
        ("125", "-1", "user_id"),
        ("00125", "408", "tenant_id"),
        ("125", "00408", "user_id"),
        ("9223372036854775808", "408", "tenant_id"),
        ("125", "9223372036854775808", "user_id"),
    ],
)
async def test_invalid_identity_rejected_before_use_case(
    channel,
    use_cases,
    method_name,
    tenant_id,
    user_id,
    invalid_field,
):
    """Проверяет обязательную identity всех публичных RPC."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        method_name,
        tenant_id=tenant_id,
        user_id=user_id,
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await execute_rpc(
            stub,
            method_name,
            request,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert exc.value.details() == (f"Invalid {invalid_field}")

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == "invalid_identity"

    assert_no_use_case_called(use_cases)


@pytest.mark.parametrize(
    "method_name",
    [
        "StartResearch",
        "GetRun",
        "CancelRun",
        "WatchRun",
    ],
)
@pytest.mark.parametrize(
    "invalid_uuid",
    [
        "",
        "invalid",
        "123",
        "00000000-0000-0000-0000-000000000000",
        "550e8400e29b41d4a716446655440000",
    ],
)
async def test_invalid_uuid_rejected_before_use_case(
    channel,
    use_cases,
    method_name,
    invalid_uuid,
):
    """Проверяет недопустимые request_id и run_id."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(method_name)

    field_name = "request_id" if method_name == "StartResearch" else "run_id"

    setattr(
        request,
        field_name,
        invalid_uuid,
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await execute_rpc(
            stub,
            method_name,
            request,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert exc.value.details() == (f"Invalid {field_name}")

    assert_no_use_case_called(use_cases)


@pytest.mark.parametrize(
    "method_name",
    [
        "StartResearch",
        "GetRun",
        "CancelRun",
        "WatchRun",
    ],
)
async def test_metadata_cannot_supply_missing_identity(
    channel,
    use_cases,
    method_name,
):
    """Проверяет запрет подстановки identity через metadata."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        method_name,
        tenant_id="",
        user_id="",
    )

    metadata = (
        ("tenant_id", TENANT_ID),
        ("user_id", USER_ID),
        ("x-tenant-id", TENANT_ID),
        ("x-user-id", USER_ID),
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await execute_rpc(
            stub,
            method_name,
            request,
            metadata=metadata,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    assert_no_use_case_called(use_cases)


@pytest.mark.parametrize(
    "method_name",
    [
        "StartResearch",
        "GetRun",
        "CancelRun",
        "WatchRun",
    ],
)
async def test_metadata_cannot_override_body_identity(
    channel,
    use_cases,
    method_name,
):
    """Проверяет невозможность изменения body identity."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        method_name,
        run_id=use_cases.run_id,
    )

    metadata = (
        ("tenant_id", "999"),
        ("user_id", "999"),
        ("x-tenant-id", "999"),
        ("x-user-id", "999"),
    )

    await execute_rpc(
        stub,
        method_name,
        request,
        metadata=metadata,
    )

    if method_name == "StartResearch":
        dto = use_cases.start_research.execute.call_args.args[0]

    elif method_name == "GetRun":
        dto = use_cases.get_run.execute.call_args.args[0]

    elif method_name == "CancelRun":
        dto = use_cases.cancel_run.execute.call_args.args[0]

    else:
        assert len(use_cases.watch_run.calls) == 1

        dto = use_cases.watch_run.calls[0]

    assert dto.identity.tenant_id == int(TENANT_ID)
    assert dto.identity.user_id == int(USER_ID)

    if method_name != "StartResearch":
        assert dto.run_id == use_cases.run_id


async def test_oversized_request_rejected_before_use_case(
    channel,
    use_cases,
):
    """Проверяет ограничение входящих gRPC-сообщений."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        "StartResearch",
    )

    # Запрос не превышает бизнес-лимит query,
    # но превышает транспортный лимит сообщения.
    request.query = "a" * 1024

    assert request.ByteSize() > MAX_RECEIVE_BYTES

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            request,
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED

    assert_no_use_case_called(use_cases)


def create_request_with_size(target_size: int):
    """Создаёт protobuf-запрос заданного бинарного размера."""
    request = create_request("StartResearch")

    request.query = "a"

    while request.ByteSize() < target_size:
        request.query += "a"

    assert request.ByteSize() == target_size

    return request


@pytest.mark.parametrize(
    "message_size",
    [
        MAX_RECEIVE_BYTES - 1,
        MAX_RECEIVE_BYTES,
    ],
)
async def test_request_within_transport_limit(
    channel,
    use_cases,
    message_size,
):
    """Проверяет запросы в пределах допустимого размера."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request_with_size(
        message_size,
    )

    response = await stub.StartResearch(
        request,
        timeout=2,
    )

    assert response.status == ai_service_pb2.ACCEPTED

    use_cases.start_research.execute.assert_awaited_once()


async def test_request_one_byte_above_transport_limit(
    channel,
    use_cases,
):
    """Проверяет отклонение сообщения на один байт больше лимита."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request_with_size(
        MAX_RECEIVE_BYTES + 1,
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            request,
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED

    assert_no_use_case_called(use_cases)


async def test_oversized_response_is_rejected(
    channel,
    use_cases,
):
    """Проверяет ограничение исходящих gRPC-сообщений."""
    use_cases.get_run.execute.return_value = GetRunResponseDTO(
        run_id=use_cases.run_id,
        status=ResearchStatus.SUCCEEDED,
        deadline_at=(datetime.now(UTC) + timedelta(seconds=120)),
        result_kind=ResultKind.FULL,
        answer=AnswerDTO(
            text="a" * 4096,
        ),
        usage=UsageDTO(),
    )

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        "GetRun",
        run_id=use_cases.run_id,
    )

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.GetRun(
            request,
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED

    use_cases.get_run.execute.assert_awaited_once()


async def test_concurrent_use_case_identity_isolation(
    channel,
    use_cases,
):
    """Проверяет отсутствие смешивания identity между RPC."""

    async def execute(request):
        # Принудительно передаём управление другим asyncio tasks.
        await asyncio.sleep(0.01)

        return StartResearchResponseDTO(
            run_id=request.request_id,
            status=ResearchStatus.ACCEPTED,
        )

    use_cases.start_research.execute.side_effect = execute

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    requests = [
        ai_service_pb2.StartResearchRequest(
            request_id=str(uuid4()),
            tenant_id=str(1000 + index),
            user_id=str(2000 + index),
            query=f"Analyze app {index}",
        )
        for index in range(30)
    ]

    responses = await asyncio.gather(
        *[
            stub.StartResearch(
                request,
                timeout=3,
            )
            for request in requests
        ]
    )

    assert len(responses) == len(requests)

    for request, response in zip(
        requests,
        responses,
        strict=True,
    ):
        assert response.run_id == request.request_id

    assert use_cases.start_research.execute.await_count == len(requests)

    received_requests = {
        str(call.args[0].request_id): call.args[0]
        for call in (use_cases.start_research.execute.await_args_list)
    }

    for request in requests:
        dto = received_requests[request.request_id]

        assert dto.identity.tenant_id == int(request.tenant_id)

        assert dto.identity.user_id == int(request.user_id)

        assert dto.query == request.query


@pytest.mark.parametrize(
    "sensitive_data",
    [
        "SELECT * FROM ai_research_runs",
        "postgresql://admin:private-password@postgres/ai",
        "Bearer private-access-token",
        "sk-private-provider-api-key",
        "Private user research query",
    ],
)
async def test_use_case_error_does_not_expose_sensitive_data(
    channel,
    use_cases,
    sensitive_data,
):
    """Проверяет безопасность ошибок Application Layer."""
    use_cases.start_research.execute.side_effect = RuntimeError(sensitive_data)

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_request("StartResearch"),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INTERNAL

    assert exc.value.details() == "Internal service error"

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == "internal_error"

    assert sensitive_data not in exc.value.details()

    assert sensitive_data not in str(metadata)


@pytest.mark.parametrize(
    "limits",
    [
        ai_service_pb2.Limits(
            max_cost_usd="NaN",
        ),
        ai_service_pb2.Limits(
            max_cost_usd="Infinity",
        ),
        ai_service_pb2.Limits(
            max_cost_usd="-0.01",
        ),
        ai_service_pb2.Limits(
            max_cost_usd="0.0000000001",
        ),
        ai_service_pb2.Limits(
            deadline_seconds=0,
        ),
    ],
)
async def test_invalid_limits_do_not_execute_use_case(
    channel,
    use_cases,
    limits,
):
    """Проверяет отклонение неверных клиентских ограничений."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        "StartResearch",
    )

    request.limits.CopyFrom(limits)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            request,
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == "validation_error"

    assert_no_use_case_called(use_cases)


async def test_invalid_cursor_does_not_execute_watch_use_case(
    channel,
    use_cases,
):
    """Проверяет отклонение неверного cursor до открытия потока."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_request(
        "WatchRun",
        run_id=use_cases.run_id,
    )

    request.after_seq = -1

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await execute_rpc(
            stub,
            "WatchRun",
            request,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["x-error-code"] == "validation_error"

    assert_no_use_case_called(use_cases)
