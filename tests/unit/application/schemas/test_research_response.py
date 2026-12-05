from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from src.application.schemas import (
    AnswerDTO,
    GetRunResponseDTO,
    RunEventDTO,
    StartResearchResponseDTO,
    UsageDTO,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)


@pytest.fixture
def deadline_at():
    """Возвращает deadline тестового исследования."""
    return datetime.now(UTC) + timedelta(seconds=120)


@pytest.mark.parametrize(
    "status",
    list(ResearchStatus),
)
def test_start_research_response(status):
    """Проверяет результат создания или повторного запроса."""
    response = StartResearchResponseDTO(
        run_id=uuid4(),
        status=status,
    )

    assert response.status == status


@pytest.mark.parametrize(
    "status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
    ],
)
def test_non_terminal_run(status, deadline_at):
    """Проверяет состояние незавершённого исследования."""
    response = GetRunResponseDTO(
        run_id=uuid4(),
        status=status,
        deadline_at=deadline_at,
    )

    assert response.answer is None
    assert response.result_kind is None
    assert response.error_code is None


@pytest.mark.parametrize(
    "result_kind",
    list(ResultKind),
)
def test_succeeded_run(result_kind, deadline_at):
    """Проверяет все допустимые виды результата."""
    response = GetRunResponseDTO(
        run_id=uuid4(),
        status=ResearchStatus.SUCCEEDED,
        deadline_at=deadline_at,
        result_kind=result_kind,
        answer=AnswerDTO(text="Research result"),
        usage=UsageDTO(),
    )

    assert response.result_kind == result_kind


def test_failed_run(deadline_at):
    """Проверяет завершение исследования с ошибкой."""
    response = GetRunResponseDTO(
        run_id=uuid4(),
        status=ResearchStatus.FAILED,
        deadline_at=deadline_at,
        error_code=ResearchErrorCode.INTERNAL_ERROR,
        usage=UsageDTO(),
    )

    assert response.answer is None


def test_succeeded_without_answer(deadline_at):
    """Проверяет обязательность Answer для успешного Run."""
    with pytest.raises(ValueError):
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.SUCCEEDED,
            deadline_at=deadline_at,
            result_kind=ResultKind.FULL,
            usage=UsageDTO(),
        )


def test_failed_without_error_code(deadline_at):
    """Проверяет обязательность error_code."""
    with pytest.raises(ValueError):
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.FAILED,
            deadline_at=deadline_at,
            usage=UsageDTO(),
        )


def test_running_with_answer(deadline_at):
    """Проверяет запрет преждевременного результата."""
    with pytest.raises(ValueError):
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.RUNNING,
            deadline_at=deadline_at,
            answer=AnswerDTO(text="Unexpected answer"),
        )


def test_terminal_without_usage(deadline_at):
    """Проверяет обязательность usage на терминальном пути."""
    with pytest.raises(ValueError):
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.CANCELLED,
            deadline_at=deadline_at,
        )


def test_naive_deadline():
    """Проверяет запрет даты без timezone."""
    with pytest.raises(ValueError):
        GetRunResponseDTO(
            run_id=uuid4(),
            status=ResearchStatus.RUNNING,
            deadline_at=datetime(2026, 12, 4),
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tokens_in": -1},
        {"tokens_out": -1},
        {"tokens_out": 2**64},
        {"llm_calls": -1},
        {"llm_calls": 2**32},
        {"tool_calls": -1},
        {"unknown_reserved_tokens": -1},
        {"usage_version": 0},
        {"cost_usd": Decimal("-0.01")},
        {"cost_usd": Decimal("NaN")},
        {"unknown_reserved_usd": Decimal("Infinity")},
    ],
)
def test_invalid_usage(kwargs):
    """Проверяет инварианты использования ресурсов."""
    with pytest.raises(ValueError):
        UsageDTO(**kwargs)


def test_unknown_usage():
    """Проверяет разделение стоимости и неизвестного резерва."""
    usage = UsageDTO(
        cost_usd=Decimal("0.01"),
        unknown_reserved_usd=Decimal("0.005"),
        unknown_reserved_tokens=1000,
        estimated=True,
    )

    assert usage.cost_usd == Decimal("0.01")

    assert usage.unknown_reserved_usd == Decimal("0.005")


def test_usage_immutable():
    """Проверяет неизменяемость UsageDTO."""
    usage = UsageDTO()

    with pytest.raises(FrozenInstanceError):
        usage.tokens_in = 100


@pytest.mark.parametrize(
    "seq",
    [0, -1, 2**63],
)
def test_invalid_event_sequence(seq):
    """Проверяет допустимый диапазон event sequence."""
    with pytest.raises(ValueError):
        RunEventDTO(
            run_id=uuid4(),
            seq=seq,
            event_type="test_event",
            payload_json="{}",
            created_at=datetime.now(UTC),
        )
