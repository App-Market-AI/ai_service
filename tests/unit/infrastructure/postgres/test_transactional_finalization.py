from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    ResearchFinalizationContextDTO,
    ResearchFinalizationResultDTO,
)
from src.domain.research.enums import (
    ResearchStatus,
    ResultKind,
)
from src.domain.research.finalization import FinalizationStatus
from src.domain.research.finalization_errors import (
    FinalizationReservationsPendingError,
)
from src.infrastructure.postgres.adapters.transactional_finalization import (
    TransactionalFinalizationAdapter,
)
from src.infrastructure.postgres.mappers.finalization import (
    FinalizationMapper,
)


@pytest.fixture
def accounting():
    """Создаёт разрешённое состояние ресурсного учёта."""
    return {
        "budget_reserved_usd": Decimal(0),
        "tokens_reserved": 0,
        "llm_calls_reserved": 0,
        "budget_unknown_usd": Decimal(0),
        "tokens_unknown": 0,
        "llm_calls_unknown": 0,
    }


def test_finalization_accepts_resolved_accounting(
    accounting,
):
    """Разрешает финализацию без активных резервирований."""
    TransactionalFinalizationAdapter._validate_resource_accounting(
        accounting,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("budget_reserved_usd", Decimal("0.01")),
        ("tokens_reserved", 1),
        ("llm_calls_reserved", 1),
        ("budget_unknown_usd", Decimal("0.01")),
        ("tokens_unknown", 1),
        ("llm_calls_unknown", 1),
    ],
)
def test_finalization_rejects_unresolved_accounting(
    accounting,
    field,
    value,
):
    """Запрещает финализацию неразрешённых ресурсов."""
    accounting[field] = value

    with pytest.raises(
        FinalizationReservationsPendingError,
    ):
        TransactionalFinalizationAdapter._validate_resource_accounting(
            accounting,
        )


@pytest.mark.parametrize(
    "parameters",
    [
        {"statement_timeout_ms": 0},
        {"lock_timeout_ms": 0},
        {"receipt_retention_seconds": 0},
        {"result_retention_days": 0},
    ],
)
def test_finalization_rejects_invalid_configuration(
    parameters,
):
    """Отклоняет некорректные настройки адаптера."""
    with pytest.raises(ValueError):
        TransactionalFinalizationAdapter(
            Mock(),
            **parameters,
        )


@pytest.mark.asyncio
async def test_finalization_replays_completed_command(
    monkeypatch,
):
    """Возвращает receipt без повторного изменения исследования."""
    context = ResearchFinalizationContextDTO(
        worker_id="worker-test",
        run_id=uuid4(),
        tenant_id=100,
        fence=5,
        finalization_request_id=uuid4(),
    )

    request = CompleteResearchDTO(
        context=context,
        result_kind=ResultKind.FULL,
        result_json='{"answer":"Completed"}',
        result_schema_version=1,
    )

    expected = ResearchFinalizationResultDTO(
        run_id=context.run_id,
        tenant_id=context.tenant_id,
        fence=context.fence,
        finalization_request_id=(context.finalization_request_id),
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
        finalized_at=datetime.now(UTC),
        event_seq=25,
    )

    session = MagicMock()

    session.begin.return_value = MagicMock()

    session_factory = MagicMock()

    session_factory.return_value.__aenter__.return_value = session

    adapter = TransactionalFinalizationAdapter(
        session_factory,
    )

    initialize = AsyncMock()

    execute_finalization = AsyncMock()

    monkeypatch.setattr(
        adapter,
        "_initialize_transaction",
        initialize,
    )

    monkeypatch.setattr(
        adapter,
        "_execute_finalization",
        execute_finalization,
    )

    command = Mock()

    command.completed_at = datetime.now(UTC)

    command.response = FinalizationMapper.response_to_dict(
        expected,
    )

    repository = Mock()

    repository.acquire = AsyncMock(
        return_value=command,
    )

    repository.complete = AsyncMock()

    monkeypatch.setattr(
        "src.infrastructure.postgres.adapters."
        "transactional_finalization.ExecutionCommandRepository",
        Mock(return_value=repository),
    )

    result = await adapter.complete(
        request=request,
    )

    assert result == expected

    repository.acquire.assert_awaited_once()

    repository.complete.assert_not_awaited()

    execute_finalization.assert_not_awaited()
