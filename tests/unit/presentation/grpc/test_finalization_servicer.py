import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import grpc
import pytest
from ai.v1 import ai_execution_pb2, ai_service_pb2

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationResultDTO,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.errors import (
    AlreadyExistsError,
    FailedPreconditionError,
    InternalError,
    InvalidArgumentError,
    ServiceUnavailableError,
)
from src.domain.research.finalization import FinalizationStatus
from src.domain.research.finalization_errors import (
    FinalizationConsistencyError,
    FinalizationError,
    FinalizationIdempotencyConflictError,
    FinalizationOwnershipChangedError,
    FinalizationReceiptExpiredError,
    FinalizationReservationsPendingError,
    FinalizationShardChangedError,
)
from src.domain.security.context import SecurityContext
from src.domain.security.enums import ServiceKind
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    UnauthenticatedError,
)
from src.domain.security.identity import ServiceIdentity
from src.presentation.grpc.interceptors.execution_context import (
    ExecutionRequestContext,
    bind_execution_request_context,
)
from src.presentation.grpc.mappers.error_mapping import map_error
from src.presentation.grpc.servicers.ai_execution import (
    AIExecutionServicer,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
def security_context():
    """Создаёт доверенную identity Worker."""
    return SecurityContext.for_worker(
        service=ServiceIdentity(
            service_kind=ServiceKind.AI_WORKER,
            subject="worker-01",
        ),
        worker_id="worker-01",
    )


@pytest.fixture
def complete_service():
    """Создаёт Mock сценария успешной финализации."""
    service = Mock()

    service.execute = AsyncMock()

    return service


@pytest.fixture
def fail_service():
    """Создаёт Mock сценария финализации с ошибкой."""
    service = Mock()

    service.execute = AsyncMock()

    return service


@pytest.fixture
def servicer(
    complete_service,
    fail_service,
):
    """Создаёт Execution Servicer с поддержкой финализации."""
    return AIExecutionServicer(
        claim_research=Mock(),
        heartbeat_batch=Mock(),
        complete_research=complete_service,
        fail_research=fail_service,
    )


@pytest.fixture
def finalization_context():
    """Создаёт корректный protobuf-контекст финализации."""
    return ai_execution_pb2.ResearchFinalizationContext(
        worker_id="worker-01",
        tenant_id="125",
        run_id=str(uuid4()),
        fence=1,
        finalization_request_id=str(uuid4()),
    )


@pytest.fixture
def complete_request(
    finalization_context,
):
    """Создаёт корректный запрос CompleteResearch."""
    return ai_execution_pb2.CompleteResearchRequest(
        context=finalization_context,
        result_kind=ai_service_pb2.FULL,
        result_json='{"answer":"Research completed"}',
        result_schema_version=1,
        warnings=["PARTIAL_EVIDENCE"],
    )


@pytest.fixture
def fail_request(
    finalization_context,
):
    """Создаёт корректный запрос FailResearch."""
    return ai_execution_pb2.FailResearchRequest(
        context=finalization_context,
        error_code="internal_error",
    )


def build_execution_context(
    security_context,
    method: str,
) -> ExecutionRequestContext:
    """Создаёт доверенный контекст указанного RPC."""
    return ExecutionRequestContext(
        worker_id="worker-01",
        rpc_method=f"/ai.v1.AIExecutionService/{method}",
        security_context=security_context,
    )


def build_result(
    request,
    *,
    status: FinalizationStatus,
    run_status: ResearchStatus | None = None,
) -> ResearchFinalizationResultDTO:
    """Создаёт результат команды финализации."""
    context = request.context

    applied = status == FinalizationStatus.APPLIED

    return ResearchFinalizationResultDTO(
        run_id=UUID(context.run_id),
        tenant_id=int(context.tenant_id),
        fence=context.fence,
        finalization_request_id=UUID(
            context.finalization_request_id,
        ),
        status=status,
        run_status=run_status,
        finalized_at=datetime.now(UTC) if applied else None,
        event_seq=5 if applied else None,
    )


async def test_complete_research_calls_use_case(
    servicer,
    complete_service,
    fail_service,
    complete_request,
    security_context,
):
    """Передаёт CompleteResearch в прикладной сценарий."""
    complete_service.execute.return_value = build_result(
        complete_request,
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
    )

    with bind_execution_request_context(
        build_execution_context(
            security_context,
            "CompleteResearch",
        ),
    ):
        response = await servicer.CompleteResearch(
            complete_request,
            Mock(),
        )

    complete_service.execute.assert_awaited_once()

    fail_service.execute.assert_not_awaited()

    command = complete_service.execute.await_args.kwargs["request"]

    assert isinstance(command, CompleteResearchDTO)

    assert command.context.worker_id == "worker-01"

    assert command.context.tenant_id == 125

    assert command.context.fence == 1

    assert command.context.finalization_request_id == UUID(
        complete_request.context.finalization_request_id,
    )

    assert response.result.status == (ai_execution_pb2.FINALIZATION_STATUS_APPLIED)

    assert response.result.run_status == (ai_service_pb2.SUCCEEDED)


async def test_fail_research_calls_use_case(
    servicer,
    complete_service,
    fail_service,
    fail_request,
    security_context,
):
    """Передаёт FailResearch в прикладной сценарий."""
    fail_service.execute.return_value = build_result(
        fail_request,
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.FAILED,
    )

    with bind_execution_request_context(
        build_execution_context(
            security_context,
            "FailResearch",
        ),
    ):
        response = await servicer.FailResearch(
            fail_request,
            Mock(),
        )

    fail_service.execute.assert_awaited_once()

    complete_service.execute.assert_not_awaited()

    command = fail_service.execute.await_args.kwargs["request"]

    assert isinstance(command, FailResearchDTO)

    assert command.context.worker_id == "worker-01"

    assert command.error_code.value == "internal_error"

    assert response.result.status == (ai_execution_pb2.FINALIZATION_STATUS_APPLIED)

    assert response.result.run_status == (ai_service_pb2.FAILED)


@pytest.mark.parametrize(
    ("method", "request_fixture"),
    [
        ("CompleteResearch", "complete_request"),
        ("FailResearch", "fail_request"),
    ],
)
async def test_finalization_requires_authentication(
    servicer,
    complete_service,
    fail_service,
    method,
    request_fixture,
    request,
):
    """Запрещает финализацию без доверенного контекста."""
    command = request.getfixturevalue(
        request_fixture,
    )

    with pytest.raises(UnauthenticatedError):
        await getattr(
            servicer,
            method,
        )(
            command,
            Mock(),
        )

    complete_service.execute.assert_not_awaited()

    fail_service.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "request_fixture"),
    [
        ("CompleteResearch", "complete_request"),
        ("FailResearch", "fail_request"),
    ],
)
async def test_finalization_rejects_foreign_worker(
    servicer,
    complete_service,
    fail_service,
    security_context,
    method,
    request_fixture,
    request,
):
    """Не позволяет Worker действовать от чужого имени."""
    command = request.getfixturevalue(
        request_fixture,
    )

    command.context.worker_id = "worker-02"

    with (
        bind_execution_request_context(
            build_execution_context(
                security_context,
                method,
            ),
        ),
        pytest.raises(SecurityIdentityMismatchError),
    ):
        await getattr(
            servicer,
            method,
        )(
            command,
            Mock(),
        )

    complete_service.execute.assert_not_awaited()

    fail_service.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "request_fixture"),
    [
        ("CompleteResearch", "complete_request"),
        ("FailResearch", "fail_request"),
    ],
)
async def test_finalization_rejects_invalid_request(
    servicer,
    complete_service,
    fail_service,
    security_context,
    method,
    request_fixture,
    request,
):
    """Отклоняет некорректный запрос до вызова Use Case."""
    command = request.getfixturevalue(
        request_fixture,
    )

    command.context.run_id = "invalid-uuid"

    with (
        bind_execution_request_context(
            build_execution_context(
                security_context,
                method,
            ),
        ),
        pytest.raises(InvalidArgumentError),
    ):
        await getattr(
            servicer,
            method,
        )(
            command,
            Mock(),
        )

    complete_service.execute.assert_not_awaited()

    fail_service.execute.assert_not_awaited()


@pytest.mark.parametrize(
    ("domain_status", "proto_status"),
    [
        (
            FinalizationStatus.LEASE_LOST,
            ai_execution_pb2.FINALIZATION_STATUS_LEASE_LOST,
        ),
        (
            FinalizationStatus.CANCEL_REQUESTED,
            ai_execution_pb2.FINALIZATION_STATUS_CANCEL_REQUESTED,
        ),
        (
            FinalizationStatus.DEADLINE_EXCEEDED,
            ai_execution_pb2.FINALIZATION_STATUS_DEADLINE_EXCEEDED,
        ),
        (
            FinalizationStatus.ALREADY_TERMINAL,
            ai_execution_pb2.FINALIZATION_STATUS_ALREADY_TERMINAL,
        ),
    ],
)
async def test_complete_preserves_business_rejection(
    servicer,
    complete_service,
    complete_request,
    security_context,
    domain_status,
    proto_status,
):
    """Возвращает бизнес-отказ без транспортной ошибки."""
    complete_service.execute.return_value = build_result(
        complete_request,
        status=domain_status,
    )

    with bind_execution_request_context(
        build_execution_context(
            security_context,
            "CompleteResearch",
        ),
    ):
        response = await servicer.CompleteResearch(
            complete_request,
            Mock(),
        )

    assert response.result.status == proto_status

    assert not response.result.HasField("run_status")

    assert not response.result.HasField("finalized_at")

    assert not response.result.HasField("event_seq")


@pytest.mark.parametrize(
    (
        "domain_error",
        "application_error",
        "grpc_status",
    ),
    [
        (
            FinalizationIdempotencyConflictError,
            AlreadyExistsError,
            grpc.StatusCode.ALREADY_EXISTS,
        ),
        (
            FinalizationReceiptExpiredError,
            FailedPreconditionError,
            grpc.StatusCode.FAILED_PRECONDITION,
        ),
        (
            FinalizationReservationsPendingError,
            FailedPreconditionError,
            grpc.StatusCode.FAILED_PRECONDITION,
        ),
        (
            FinalizationShardChangedError,
            ServiceUnavailableError,
            grpc.StatusCode.UNAVAILABLE,
        ),
        (
            FinalizationOwnershipChangedError,
            ServiceUnavailableError,
            grpc.StatusCode.UNAVAILABLE,
        ),
        (
            FinalizationConsistencyError,
            InternalError,
            grpc.StatusCode.INTERNAL,
        ),
        (
            FinalizationError,
            InternalError,
            grpc.StatusCode.INTERNAL,
        ),
    ],
)
@pytest.mark.parametrize(
    (
        "method",
        "request_fixture",
        "service_fixture",
    ),
    [
        (
            "CompleteResearch",
            "complete_request",
            "complete_service",
        ),
        (
            "FailResearch",
            "fail_request",
            "fail_service",
        ),
    ],
)
async def test_finalization_maps_domain_errors(
    servicer,
    security_context,
    domain_error,
    application_error,
    grpc_status,
    method,
    request_fixture,
    service_fixture,
    request,
):
    """Преобразует ошибки финализации в безопасный gRPC статус."""
    command = request.getfixturevalue(
        request_fixture,
    )

    service = request.getfixturevalue(
        service_fixture,
    )

    internal_message = "Sensitive infrastructure message"

    service.execute.side_effect = domain_error(
        internal_message,
    )

    with (
        bind_execution_request_context(
            build_execution_context(
                security_context,
                method,
            ),
        ),
        pytest.raises(application_error) as captured,
    ):
        await getattr(
            servicer,
            method,
        )(
            command,
            Mock(),
        )

    mapped = map_error(
        captured.value,
    )

    assert mapped.status_code == grpc_status

    assert internal_message not in mapped.message

    service.execute.assert_awaited_once()


@pytest.mark.parametrize(
    ("method", "request_fixture"),
    [
        ("CompleteResearch", "complete_request"),
        ("FailResearch", "fail_request"),
    ],
)
async def test_finalization_disabled_without_use_case(
    security_context,
    method,
    request_fixture,
    request,
):
    """Не выполняет финализацию без подключённого Runtime."""
    servicer = AIExecutionServicer(
        claim_research=Mock(),
        heartbeat_batch=Mock(),
    )

    command = request.getfixturevalue(
        request_fixture,
    )

    with (
        bind_execution_request_context(
            build_execution_context(
                security_context,
                method,
            ),
        ),
        pytest.raises(ServiceUnavailableError),
    ):
        await getattr(
            servicer,
            method,
        )(
            command,
            Mock(),
        )


@pytest.mark.parametrize(
    (
        "method",
        "request_fixture",
        "service_fixture",
    ),
    [
        (
            "CompleteResearch",
            "complete_request",
            "complete_service",
        ),
        (
            "FailResearch",
            "fail_request",
            "fail_service",
        ),
    ],
)
async def test_finalization_propagates_cancellation(
    servicer,
    security_context,
    method,
    request_fixture,
    service_fixture,
    request,
):
    """Не подавляет отмену выполнения gRPC запроса."""
    command = request.getfixturevalue(
        request_fixture,
    )

    service = request.getfixturevalue(
        service_fixture,
    )

    service.execute.side_effect = asyncio.CancelledError()

    with (
        bind_execution_request_context(
            build_execution_context(
                security_context,
                method,
            ),
        ),
        pytest.raises(asyncio.CancelledError),
    ):
        await getattr(
            servicer,
            method,
        )(
            command,
            Mock(),
        )


async def test_complete_preserves_idempotency_key(
    servicer,
    complete_service,
    complete_request,
    security_context,
):
    """Сохраняет идентификатор команды при повторном RPC."""
    complete_service.execute.return_value = build_result(
        complete_request,
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
    )

    execution_context = build_execution_context(
        security_context,
        "CompleteResearch",
    )

    with bind_execution_request_context(
        execution_context,
    ):
        first = await servicer.CompleteResearch(
            complete_request,
            Mock(),
        )

        second = await servicer.CompleteResearch(
            complete_request,
            Mock(),
        )

    assert first == second

    assert complete_service.execute.await_count == 2

    commands = [
        call.kwargs["request"] for call in complete_service.execute.await_args_list
    ]

    assert commands[0] == commands[1]

    assert commands[0].context.finalization_request_id == UUID(
        complete_request.context.finalization_request_id,
    )
