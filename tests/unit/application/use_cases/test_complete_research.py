import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.application.ports.finalization_repository import (
    FinalizationRepositoryPort,
)
from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    ResearchFinalizationContextDTO,
    ResearchFinalizationResultDTO,
)
from src.application.use_cases.complete_research import (
    CompleteResearchUseCase,
)
from src.domain.research.enums import (
    ResearchStatus,
    ResultKind,
)
from src.domain.research.finalization import (
    FinalizationStatus,
)
from src.domain.research.finalization_errors import (
    FinalizationConsistencyError,
    FinalizationIdempotencyConflictError,
    FinalizationOwnershipChangedError,
    FinalizationReceiptExpiredError,
    FinalizationReservationsPendingError,
    FinalizationShardChangedError,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
def repository():
    """Создаёт Mock репозитория финализации."""
    return AsyncMock(
        spec=FinalizationRepositoryPort,
    )


@pytest.fixture
def use_case(repository):
    """Создаёт сценарий успешной финализации."""
    return CompleteResearchUseCase(
        repository=repository,
    )


@pytest.fixture
def complete_request():
    """Создаёт корректную команду завершения исследования."""
    return CompleteResearchDTO(
        context=ResearchFinalizationContextDTO(
            worker_id="worker-01",
            run_id=uuid4(),
            tenant_id=125,
            fence=1,
            finalization_request_id=uuid4(),
        ),
        result_kind=ResultKind.FULL,
        result_json='{"answer":"Research completed"}',
        result_schema_version=1,
        warnings=(),
    )


@pytest.fixture
def applied_response(complete_request):
    """Создаёт результат успешно выполненной команды."""
    context = complete_request.context

    return ResearchFinalizationResultDTO(
        run_id=context.run_id,
        tenant_id=context.tenant_id,
        fence=context.fence,
        finalization_request_id=(context.finalization_request_id),
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
        finalized_at=datetime.now(UTC),
        event_seq=5,
    )


async def test_complete_research_returns_repository_result(
    use_case,
    repository,
    complete_request,
    applied_response,
):
    """Возвращает результат успешной финализации без изменений."""
    repository.complete.return_value = applied_response

    response = await use_case.execute(
        request=complete_request,
    )

    assert response is applied_response

    repository.complete.assert_awaited_once_with(
        request=complete_request,
    )

    repository.fail.assert_not_awaited()


@pytest.mark.parametrize(
    "status",
    [
        FinalizationStatus.LEASE_LOST,
        FinalizationStatus.CANCEL_REQUESTED,
        FinalizationStatus.DEADLINE_EXCEEDED,
        FinalizationStatus.ALREADY_TERMINAL,
    ],
)
async def test_complete_research_preserves_rejection_status(
    use_case,
    repository,
    complete_request,
    status,
):
    """Возвращает отказ репозитория без преобразования статуса."""
    context = complete_request.context

    expected_response = ResearchFinalizationResultDTO(
        run_id=context.run_id,
        tenant_id=context.tenant_id,
        fence=context.fence,
        finalization_request_id=(context.finalization_request_id),
        status=status,
    )

    repository.complete.return_value = expected_response

    response = await use_case.execute(
        request=complete_request,
    )

    assert response is expected_response

    assert response.status == status
    assert response.run_status is None
    assert response.finalized_at is None
    assert response.event_seq is None

    repository.complete.assert_awaited_once_with(
        request=complete_request,
    )

    repository.fail.assert_not_awaited()


async def test_complete_research_preserves_command_identity(
    use_case,
    repository,
    complete_request,
    applied_response,
):
    """Не изменяет идентификатор идемпотентной команды."""
    repository.complete.return_value = applied_response

    await use_case.execute(
        request=complete_request,
    )

    actual_request = repository.complete.await_args.kwargs["request"]

    assert actual_request is complete_request

    assert actual_request.context == (complete_request.context)

    assert actual_request.context.finalization_request_id == (
        complete_request.context.finalization_request_id
    )


async def test_complete_research_delegates_repeated_command(
    use_case,
    repository,
    complete_request,
    applied_response,
):
    """Передаёт повторную команду репозиторию без локального кеширования."""
    repository.complete.return_value = applied_response

    first_response = await use_case.execute(
        request=complete_request,
    )

    second_response = await use_case.execute(
        request=complete_request,
    )

    assert first_response is applied_response
    assert second_response is applied_response

    assert repository.complete.await_count == 2

    for call in repository.complete.await_args_list:
        assert call.kwargs["request"] is complete_request

    repository.fail.assert_not_awaited()


async def test_complete_research_preserves_result_payload(
    use_case,
    repository,
    complete_request,
    applied_response,
):
    """Передаёт результат исследования без дополнительных изменений."""
    request = replace(
        complete_request,
        result_json='{"answer":"Partial result"}',
        result_kind=ResultKind.PARTIAL,
        warnings=("PARTIAL_EVIDENCE",),
    )

    repository.complete.return_value = applied_response

    await use_case.execute(
        request=request,
    )

    repository.complete.assert_awaited_once_with(
        request=request,
    )

    actual_request = repository.complete.await_args.kwargs["request"]

    assert actual_request is request

    assert actual_request.result_kind == ResultKind.PARTIAL

    assert actual_request.result_json == request.result_json

    assert actual_request.result_schema_version == (request.result_schema_version)

    assert actual_request.warnings == ("PARTIAL_EVIDENCE",)


@pytest.mark.parametrize(
    "error_type",
    [
        FinalizationConsistencyError,
        FinalizationIdempotencyConflictError,
        FinalizationReceiptExpiredError,
        FinalizationShardChangedError,
        FinalizationReservationsPendingError,
        FinalizationOwnershipChangedError,
    ],
)
async def test_complete_research_propagates_domain_error(
    use_case,
    repository,
    complete_request,
    error_type,
):
    """Передаёт доменное исключение вызывающему слою."""
    error = error_type(
        "Finalization domain error",
    )

    repository.complete.side_effect = error

    with pytest.raises(error_type) as captured:
        await use_case.execute(
            request=complete_request,
        )

    assert captured.value is error

    repository.complete.assert_awaited_once_with(
        request=complete_request,
    )

    repository.fail.assert_not_awaited()


async def test_complete_research_propagates_unexpected_error(
    use_case,
    repository,
    complete_request,
):
    """Не скрывает непредвиденные ошибки инфраструктуры."""
    error = RuntimeError(
        "Unexpected repository failure",
    )

    repository.complete.side_effect = error

    with pytest.raises(RuntimeError) as captured:
        await use_case.execute(
            request=complete_request,
        )

    assert captured.value is error

    repository.complete.assert_awaited_once_with(
        request=complete_request,
    )

    repository.fail.assert_not_awaited()


async def test_complete_research_propagates_cancellation(
    use_case,
    repository,
    complete_request,
):
    """Не подавляет отмену асинхронного выполнения."""
    repository.complete.side_effect = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await use_case.execute(
            request=complete_request,
        )

    repository.complete.assert_awaited_once_with(
        request=complete_request,
    )

    repository.fail.assert_not_awaited()
