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
    FailResearchDTO,
    ResearchFinalizationContextDTO,
    ResearchFinalizationResultDTO,
)
from src.application.use_cases.fail_research import (
    FailResearchUseCase,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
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
    """Создаёт сценарий финализации с ошибкой."""
    return FailResearchUseCase(
        repository=repository,
    )


@pytest.fixture
def fail_request():
    """Создаёт корректную команду завершения с ошибкой."""
    return FailResearchDTO(
        context=ResearchFinalizationContextDTO(
            worker_id="worker-01",
            run_id=uuid4(),
            tenant_id=125,
            fence=1,
            finalization_request_id=uuid4(),
        ),
        error_code=ResearchErrorCode.INTERNAL_ERROR,
    )


@pytest.fixture
def applied_response(fail_request):
    """Создаёт результат успешно выполненной команды FailResearch."""
    context = fail_request.context

    return ResearchFinalizationResultDTO(
        run_id=context.run_id,
        tenant_id=context.tenant_id,
        fence=context.fence,
        finalization_request_id=(context.finalization_request_id),
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.FAILED,
        finalized_at=datetime.now(UTC),
        event_seq=5,
    )


async def test_fail_research_returns_repository_result(
    use_case,
    repository,
    fail_request,
    applied_response,
):
    """Возвращает результат финализации с ошибкой без изменений."""
    repository.fail.return_value = applied_response

    response = await use_case.execute(
        request=fail_request,
    )

    assert response is applied_response

    repository.fail.assert_awaited_once_with(
        request=fail_request,
    )

    repository.complete.assert_not_awaited()


@pytest.mark.parametrize(
    "status",
    [
        FinalizationStatus.LEASE_LOST,
        FinalizationStatus.CANCEL_REQUESTED,
        FinalizationStatus.DEADLINE_EXCEEDED,
        FinalizationStatus.ALREADY_TERMINAL,
    ],
)
async def test_fail_research_preserves_rejection_status(
    use_case,
    repository,
    fail_request,
    status,
):
    """Возвращает отказ репозитория без изменения статуса."""
    context = fail_request.context

    expected_response = ResearchFinalizationResultDTO(
        run_id=context.run_id,
        tenant_id=context.tenant_id,
        fence=context.fence,
        finalization_request_id=(context.finalization_request_id),
        status=status,
    )

    repository.fail.return_value = expected_response

    response = await use_case.execute(
        request=fail_request,
    )

    assert response is expected_response

    assert response.status == status
    assert response.run_status is None
    assert response.finalized_at is None
    assert response.event_seq is None

    repository.fail.assert_awaited_once_with(
        request=fail_request,
    )

    repository.complete.assert_not_awaited()


async def test_fail_research_preserves_command_identity(
    use_case,
    repository,
    fail_request,
    applied_response,
):
    """Сохраняет исходный идентификатор команды."""
    repository.fail.return_value = applied_response

    await use_case.execute(
        request=fail_request,
    )

    actual_request = repository.fail.await_args.kwargs["request"]

    assert actual_request is fail_request

    assert actual_request.context == (fail_request.context)

    assert actual_request.context.finalization_request_id == (
        fail_request.context.finalization_request_id
    )


async def test_fail_research_delegates_repeated_command(
    use_case,
    repository,
    fail_request,
    applied_response,
):
    """Передаёт повторную команду репозиторию для идемпотентной обработки."""
    repository.fail.return_value = applied_response

    first_response = await use_case.execute(
        request=fail_request,
    )

    second_response = await use_case.execute(
        request=fail_request,
    )

    assert first_response is applied_response
    assert second_response is applied_response

    assert repository.fail.await_count == 2

    for call in repository.fail.await_args_list:
        assert call.kwargs["request"] is fail_request

    repository.complete.assert_not_awaited()


async def test_fail_research_preserves_error_code(
    use_case,
    repository,
    fail_request,
    applied_response,
):
    """Передаёт исходный код ошибки без преобразования."""
    request = replace(
        fail_request,
        error_code=ResearchErrorCode.LLM_UNAVAILABLE,
    )

    repository.fail.return_value = applied_response

    await use_case.execute(
        request=request,
    )

    repository.fail.assert_awaited_once_with(
        request=request,
    )

    actual_request = repository.fail.await_args.kwargs["request"]

    assert actual_request is request

    assert actual_request.error_code == (ResearchErrorCode.LLM_UNAVAILABLE)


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
async def test_fail_research_propagates_domain_error(
    use_case,
    repository,
    fail_request,
    error_type,
):
    """Передаёт доменное исключение вызывающему слою."""
    error = error_type(
        "Finalization domain error",
    )

    repository.fail.side_effect = error

    with pytest.raises(error_type) as captured:
        await use_case.execute(
            request=fail_request,
        )

    assert captured.value is error

    repository.fail.assert_awaited_once_with(
        request=fail_request,
    )

    repository.complete.assert_not_awaited()


async def test_fail_research_propagates_unexpected_error(
    use_case,
    repository,
    fail_request,
):
    """Не скрывает непредвиденные ошибки инфраструктуры."""
    error = RuntimeError(
        "Unexpected repository failure",
    )

    repository.fail.side_effect = error

    with pytest.raises(RuntimeError) as captured:
        await use_case.execute(
            request=fail_request,
        )

    assert captured.value is error

    repository.fail.assert_awaited_once_with(
        request=fail_request,
    )

    repository.complete.assert_not_awaited()


async def test_fail_research_propagates_cancellation(
    use_case,
    repository,
    fail_request,
):
    """Не подавляет отмену асинхронного выполнения."""
    repository.fail.side_effect = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await use_case.execute(
            request=fail_request,
        )

    repository.fail.assert_awaited_once_with(
        request=fail_request,
    )

    repository.complete.assert_not_awaited()
