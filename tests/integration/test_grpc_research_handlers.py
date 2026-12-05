import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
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
from src.domain.research.errors import (
    ResearchNotFoundError,
    ResourceExhaustedError,
)
from src.presentation.grpc.server import GrpcServer
from src.presentation.grpc.servicers import AIService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
]


class FakeWatchRun:
    """Контролируемый поток событий для интеграционных тестов."""

    def __init__(self):
        self.request: WatchRunDTO | None = None

        self.closed = asyncio.Event()

        self.block = False

        self.error: Exception | None = None

    async def execute(
        self,
        request: WatchRunDTO,
    ) -> AsyncGenerator[RunEventDTO, None]:  # noqa: UP043
        """Возвращает тестовые события."""
        self.request = request

        try:
            for seq in range(
                request.after_seq + 1,
                request.after_seq + 4,
            ):
                yield RunEventDTO(
                    run_id=request.run_id,
                    seq=seq,
                    event_type="test_event",
                    payload_json="{}",
                    created_at=datetime.now(UTC),
                )

                if self.error is not None:
                    raise self.error

                if self.block:
                    await asyncio.Event().wait()

        finally:
            self.closed.set()


@pytest.fixture
def run_id():
    """Создаёт идентификатор исследования."""
    return uuid4()


@pytest.fixture
def start_research(run_id):
    """Создаёт fake StartResearch Use Case."""
    use_case = AsyncMock()

    use_case.execute.return_value = StartResearchResponseDTO(
        run_id=run_id,
        status=ResearchStatus.ACCEPTED,
    )

    return use_case


@pytest.fixture
def get_run(run_id):
    """Создаёт fake GetRun Use Case."""
    use_case = AsyncMock()

    use_case.execute.return_value = GetRunResponseDTO(
        run_id=run_id,
        status=ResearchStatus.SUCCEEDED,
        deadline_at=(datetime.now(UTC) + timedelta(seconds=120)),
        result_kind=ResultKind.FULL,
        answer=AnswerDTO(
            text="Spotify research completed",
        ),
        usage=UsageDTO(
            tokens_in=1000,
            tokens_out=200,
            cost_usd=Decimal("0.001"),
        ),
    )

    return use_case


@pytest.fixture
def cancel_run():
    """Создаёт fake CancelRun Use Case."""
    use_case = AsyncMock()

    use_case.execute.return_value = CancelRunResponseDTO(
        status=ResearchStatus.RUNNING,
        cancel_requested=True,
    )

    return use_case


@pytest.fixture
def watch_run():
    """Создаёт fake WatchRun Use Case."""
    return FakeWatchRun()


@pytest_asyncio.fixture
async def channel(
    start_research,
    get_run,
    cancel_run,
    watch_run,
):
    """Запускает реальный AIService с внедрёнными Use Cases."""
    config = settings.model_copy(
        update={
            "APP_ENV": "testing",
            "GRPC_REFLECTION_ENABLED": False,
            "GRPC_LOGGING_INTERCEPTOR_ENABLED": True,
            "GRPC_SHUTDOWN_GRACE": 0.1,
        },
    )

    servicer = AIService(
        start_research=start_research,
        get_run=get_run,
        cancel_run=cancel_run,
        watch_run=watch_run,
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
        ) as channel:
            await asyncio.wait_for(
                channel.channel_ready(),
                timeout=2,
            )

            yield channel

    finally:
        await server.stop()


def create_start_request():
    """Создаёт валидный запрос исследования."""
    return ai_service_pb2.StartResearchRequest(
        request_id=str(uuid4()),
        tenant_id="125",
        user_id="408",
        query=" Analyze Spotify ",
        limits=ai_service_pb2.Limits(
            max_cost_usd="0.05",
        ),
    )


async def test_start_research_handler(
    channel,
    start_research,
    run_id,
):
    """Проверяет полный pipeline StartResearch."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_start_request()

    response = await stub.StartResearch(
        request,
        timeout=2,
    )

    assert response.run_id == str(run_id)

    assert response.status == ai_service_pb2.ACCEPTED

    start_research.execute.assert_awaited_once()

    dto = start_research.execute.call_args.args[0]

    assert str(dto.request_id) == request.request_id

    assert dto.identity.tenant_id == 125

    assert dto.identity.user_id == 408

    assert dto.query == "Analyze Spotify"

    assert dto.limits.max_cost_usd == Decimal("0.05")


async def test_get_run_handler(
    channel,
    get_run,
    run_id,
):
    """Проверяет вызов GetRun Use Case и сериализацию."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    response = await stub.GetRun(
        ai_service_pb2.GetRunRequest(
            run_id=str(run_id),
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    assert response.run.run_id == str(run_id)

    assert response.run.status == ai_service_pb2.SUCCEEDED

    assert response.run.answer.text == ("Spotify research completed")

    assert response.run.usage.cost_usd == "0.001"

    get_run.execute.assert_awaited_once()

    dto = get_run.execute.call_args.args[0]

    assert dto.run_id == run_id

    assert dto.identity.tenant_id == 125


async def test_cancel_run_handler(
    channel,
    cancel_run,
    run_id,
):
    """Проверяет вызов CancelRun Use Case."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    response = await stub.CancelRun(
        ai_service_pb2.CancelRunRequest(
            run_id=str(run_id),
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    assert response.status == ai_service_pb2.RUNNING

    assert response.cancel_requested

    cancel_run.execute.assert_awaited_once()

    dto = cancel_run.execute.call_args.args[0]

    assert dto.run_id == run_id

    assert dto.identity.user_id == 408


async def test_watch_run_handler(
    channel,
    watch_run,
    run_id,
):
    """Проверяет передачу событий и cursor."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(run_id),
            tenant_id="125",
            user_id="408",
            after_seq=10,
        ),
        timeout=2,
    )

    events = [event async for event in call]

    assert [event.seq for event in events] == [
        11,
        12,
        13,
    ]

    assert all(event.run_id == str(run_id) for event in events)

    assert watch_run.request is not None

    assert watch_run.request.after_seq == 10

    assert watch_run.closed.is_set()


async def test_invalid_identity_does_not_execute_use_case(
    channel,
    start_research,
):
    """Проверяет отсутствие вызова Use Case при неверной identity."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_start_request()

    request.tenant_id = "0"

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            request,
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    start_research.execute.assert_not_awaited()


async def test_invalid_query_does_not_execute_use_case(
    channel,
    start_research,
):
    """Проверяет отсутствие вызова Use Case при неверном query."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_start_request()

    request.query = "   "

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            request,
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    start_research.execute.assert_not_awaited()


async def test_use_case_error_mapping(
    channel,
    start_research,
):
    """Проверяет преобразование исключения Application Layer."""
    start_research.execute.side_effect = ResourceExhaustedError(
        retry_after_seconds=3,
    )

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_start_request(),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED

    metadata = dict(exc.value.trailing_metadata() or ())

    assert metadata["retry-after"] == "3"

    assert metadata["x-error-code"] == "resource_exhausted"


async def test_get_run_not_found(
    channel,
    get_run,
    run_id,
):
    """Проверяет преобразование ошибки отсутствующего Run."""
    get_run.execute.side_effect = ResearchNotFoundError()

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.GetRun(
            ai_service_pb2.GetRunRequest(
                run_id=str(run_id),
                tenant_id="125",
                user_id="408",
            ),
            timeout=2,
        )

    assert exc.value.code() == grpc.StatusCode.NOT_FOUND


async def test_start_research_deadline(
    channel,
    start_research,
):
    """Проверяет распространение deadline в Application Layer."""
    cancelled = asyncio.Event()

    async def execute(request):
        try:
            await asyncio.sleep(60)

        finally:
            cancelled.set()

    start_research.execute.side_effect = execute

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.StartResearch(
            create_start_request(),
            timeout=0.5,
        )

    assert exc.value.code() == grpc.StatusCode.DEADLINE_EXCEEDED

    await asyncio.wait_for(
        cancelled.wait(),
        timeout=2,
    )


async def test_watch_run_cancellation(
    channel,
    watch_run,
    cancel_run,
    run_id,
):
    """Проверяет закрытие стрима без отмены исследования."""
    watch_run.block = True

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(run_id),
            tenant_id="125",
            user_id="408",
        ),
        timeout=5,
    )

    try:
        event = await call.read()

        assert event.seq == 1

        call.cancel()

        await asyncio.wait_for(
            watch_run.closed.wait(),
            timeout=2,
        )

        assert await call.code() == grpc.StatusCode.CANCELLED

        cancel_run.execute.assert_not_awaited()

    finally:
        call.cancel()


async def test_watch_run_error(
    channel,
    watch_run,
    run_id,
):
    """Проверяет ошибку во время передачи событий."""
    watch_run.error = ResearchNotFoundError()

    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    call = stub.WatchRun(
        ai_service_pb2.WatchRunRequest(
            run_id=str(run_id),
            tenant_id="125",
            user_id="408",
        ),
        timeout=2,
    )

    try:
        event = await call.read()

        assert event.seq == 1

        with pytest.raises(grpc.aio.AioRpcError) as exc:
            await call.read()

        assert exc.value.code() == grpc.StatusCode.NOT_FOUND

        assert watch_run.closed.is_set()

    finally:
        call.cancel()


async def test_start_handler_does_not_apply_admission_policy(
    channel,
    start_research,
):
    """Проверяет делегирование admission policy в Use Case."""
    stub = ai_service_pb2_grpc.AIServiceStub(channel)

    request = create_start_request()

    request.limits.max_cost_usd = "1.00"

    response = await stub.StartResearch(
        request,
        timeout=2,
    )

    assert response.status == ai_service_pb2.ACCEPTED

    dto = start_research.execute.call_args.args[0]

    assert dto.limits.max_cost_usd == Decimal("1.00")
