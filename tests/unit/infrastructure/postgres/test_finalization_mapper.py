from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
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
    FinalizationConsistencyError,
)
from src.infrastructure.postgres.mappers.finalization import (
    FinalizationMapper,
)


@pytest.fixture
def request_dto():
    """Создаёт команду успешной финализации."""
    return CompleteResearchDTO(
        context=ResearchFinalizationContextDTO(
            worker_id="worker-test",
            run_id=uuid4(),
            tenant_id=100,
            fence=5,
            finalization_request_id=uuid4(),
        ),
        result_kind=ResultKind.FULL,
        result_json='{"answer":"Completed"}',
        result_schema_version=1,
    )


@pytest.fixture
def response_dto(request_dto):
    """Создаёт подтверждённый результат финализации."""
    context = request_dto.context

    return ResearchFinalizationResultDTO(
        run_id=context.run_id,
        tenant_id=context.tenant_id,
        fence=context.fence,
        finalization_request_id=(context.finalization_request_id),
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
        finalized_at=datetime.now(UTC),
        event_seq=25,
    )


def test_mapper_restores_applied_receipt(
    request_dto,
    response_dto,
):
    """Восстанавливает исходный результат команды."""
    serialized = FinalizationMapper.response_to_dict(
        response_dto,
    )

    restored = FinalizationMapper.response_from_dict(
        request=request_dto,
        response=serialized,
    )

    assert restored == response_dto


@pytest.mark.parametrize(
    "status",
    [
        FinalizationStatus.LEASE_LOST,
        FinalizationStatus.CANCEL_REQUESTED,
        FinalizationStatus.DEADLINE_EXCEEDED,
        FinalizationStatus.ALREADY_TERMINAL,
    ],
)
def test_mapper_restores_rejected_receipt(
    request_dto,
    response_dto,
    status,
):
    """Восстанавливает результат отклонённой команды."""
    response = replace(
        response_dto,
        status=status,
        run_status=None,
        finalized_at=None,
        event_seq=None,
    )

    restored = FinalizationMapper.response_from_dict(
        request=request_dto,
        response=FinalizationMapper.response_to_dict(
            response,
        ),
    )

    assert restored == response


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("run_id", str(uuid4())),
        ("tenant_id", 999),
        ("fence", 999),
        ("finalization_request_id", str(uuid4())),
    ],
)
def test_mapper_rejects_identity_mismatch(
    request_dto,
    response_dto,
    field,
    value,
):
    """Отклоняет receipt другого поколения исследования."""
    serialized = FinalizationMapper.response_to_dict(
        response_dto,
    )

    serialized[field] = value

    with pytest.raises(
        FinalizationConsistencyError,
        match="receipt identity mismatch",
    ):
        FinalizationMapper.response_from_dict(
            request=request_dto,
            response=serialized,
        )


def test_mapper_rejects_unknown_version(
    request_dto,
    response_dto,
):
    """Отклоняет неподдерживаемую версию receipt."""
    serialized = FinalizationMapper.response_to_dict(
        response_dto,
    )

    serialized["version"] = 999

    with pytest.raises(FinalizationConsistencyError):
        FinalizationMapper.response_from_dict(
            request=request_dto,
            response=serialized,
        )


def test_mapper_rejects_wrong_terminal_status(
    request_dto,
    response_dto,
):
    """Запрещает Fail Receipt для Complete команды."""
    serialized = FinalizationMapper.response_to_dict(
        response_dto,
    )

    serialized["run_status"] = "failed"

    with pytest.raises(
        FinalizationConsistencyError,
        match="operation mismatch",
    ):
        FinalizationMapper.response_from_dict(
            request=request_dto,
            response=serialized,
        )


def test_mapper_builds_usage_snapshot():
    """Создаёт существующий формат Usage Snapshot."""
    run = {
        "tokens_in": 100,
        "tokens_out": 50,
        "budget_spent_usd": Decimal("0.001200000"),
        "llm_calls": 1,
        "tool_calls": 2,
        "budget_unknown_usd": Decimal(0),
        "tokens_unknown": 0,
        "usage_estimated": False,
        "usage_version": 3,
    }

    usage = FinalizationMapper.usage_to_dict(
        run,
    )

    assert usage == {
        "tokens_in": 100,
        "tokens_out": 50,
        "cost_usd": "0.0012",
        "llm_calls": 1,
        "tool_calls": 2,
        "unknown_reserved_usd": "0",
        "unknown_reserved_tokens": 0,
        "estimated": False,
        "usage_version": 3,
    }
