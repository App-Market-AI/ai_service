from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from src.application.schemas.research_finalization import (
    MAX_RESULT_JSON_BYTES,
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationContextDTO,
    ResearchFinalizationResultDTO,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.domain.research.finalization import (
    FinalizationStatus,
)


@pytest.fixture
def finalization_context():
    """Создаёт корректный контекст финализации."""
    return ResearchFinalizationContextDTO(
        worker_id="worker-test",
        run_id=uuid4(),
        tenant_id=100,
        fence=5,
        finalization_request_id=uuid4(),
    )


@pytest.fixture
def complete_request(finalization_context):
    """Создаёт корректную команду завершения."""
    return CompleteResearchDTO(
        context=finalization_context,
        result_kind=ResultKind.FULL,
        result_json='{"answer": "Research completed"}',
        result_schema_version=1,
    )


def test_finalization_context_is_immutable(
    finalization_context,
):
    """Запрещает изменение идентификаторов команды."""
    with pytest.raises(FrozenInstanceError):
        finalization_context.fence = 10


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("worker_id", ""),
        ("worker_id", "worker 01"),
        ("worker_id", "x" * 129),
        ("run_id", UUID(int=0)),
        ("tenant_id", 0),
        ("tenant_id", True),
        ("fence", 0),
        ("fence", -1),
        ("fence", True),
        ("finalization_request_id", UUID(int=0)),
    ],
)
def test_finalization_rejects_invalid_context(
    finalization_context,
    field,
    value,
):
    """Отклоняет некорректные идентификаторы команды."""
    with pytest.raises(ValueError):
        replace(
            finalization_context,
            **{field: value},
        )


def test_complete_normalizes_result_json(
    complete_request,
):
    """Нормализует порядок ключей итогового результата."""
    request = replace(
        complete_request,
        result_json='{"b": 2, "a": 1}',
    )

    assert request.result_json == '{"a":1,"b":2}'


def test_complete_normalizes_warnings(
    complete_request,
):
    """Нормализует порядок кодов предупреждений."""
    request = replace(
        complete_request,
        warnings=("WARNING_B", "WARNING_A"),
    )

    assert request.warnings == (
        "WARNING_A",
        "WARNING_B",
    )


@pytest.mark.parametrize(
    "result_json",
    [
        "",
        "invalid-json",
        "null",
        "[]",
        "42",
        '{"answer": NaN}',
        '{"answer": Infinity}',
        '{"answer": -Infinity}',
        r'{"answer": "\u0000"}',
    ],
)
def test_complete_rejects_invalid_json(
    complete_request,
    result_json,
):
    """Отклоняет некорректный итоговый JSON."""
    with pytest.raises(
        ValueError,
        match="Invalid research result JSON",
    ):
        replace(
            complete_request,
            result_json=result_json,
        )


def test_complete_rejects_large_result(
    complete_request,
):
    """Отклоняет результат, превышающий ограничение размера."""
    large_json = '{"answer":"' + "x" * MAX_RESULT_JSON_BYTES + '"}'

    with pytest.raises(ValueError):
        replace(
            complete_request,
            result_json=large_json,
        )


@pytest.mark.parametrize(
    "version",
    [
        0,
        -1,
        True,
        2**32,
    ],
)
def test_complete_rejects_invalid_schema_version(
    complete_request,
    version,
):
    """Отклоняет некорректную версию схемы результата."""
    with pytest.raises(ValueError):
        replace(
            complete_request,
            result_schema_version=version,
        )


@pytest.mark.parametrize(
    "warnings",
    [
        ("",),
        ("lowercase_warning",),
        ("INVALID WARNING",),
        ("x" * 65,),
        ("WARNING_A", "WARNING_A"),
    ],
)
def test_complete_rejects_invalid_warnings(
    complete_request,
    warnings,
):
    """Отклоняет некорректные коды предупреждений."""
    with pytest.raises(ValueError):
        replace(
            complete_request,
            warnings=warnings,
        )


def test_fail_accepts_domain_error_code(
    finalization_context,
):
    """Принимает поддерживаемый доменный код ошибки."""
    request = FailResearchDTO(
        context=finalization_context,
        error_code=ResearchErrorCode.INTERNAL_ERROR,
    )

    assert request.error_code == ResearchErrorCode.INTERNAL_ERROR


def test_fail_rejects_deadline_error_code(
    finalization_context,
):
    """Запрещает подмену серверного Expire перехода."""
    with pytest.raises(
        ValueError,
        match="Deadline failure requires expiration",
    ):
        FailResearchDTO(
            context=finalization_context,
            error_code=ResearchErrorCode.DEADLINE_EXCEEDED,
        )


def test_result_accepts_applied_finalization(
    finalization_context,
):
    """Принимает подтверждённый терминальный результат."""
    result = ResearchFinalizationResultDTO(
        run_id=finalization_context.run_id,
        tenant_id=finalization_context.tenant_id,
        fence=finalization_context.fence,
        finalization_request_id=(finalization_context.finalization_request_id),
        status=FinalizationStatus.APPLIED,
        run_status=ResearchStatus.SUCCEEDED,
        finalized_at=datetime.now(UTC),
        event_seq=10,
    )

    assert result.status == FinalizationStatus.APPLIED

    assert result.event_seq == 10


def test_result_requires_terminal_metadata(
    finalization_context,
):
    """Требует терминальные поля для успешной финализации."""
    with pytest.raises(
        ValueError,
        match="Applied finalization requires terminal metadata",
    ):
        ResearchFinalizationResultDTO(
            run_id=finalization_context.run_id,
            tenant_id=finalization_context.tenant_id,
            fence=finalization_context.fence,
            finalization_request_id=(finalization_context.finalization_request_id),
            status=FinalizationStatus.APPLIED,
        )


def test_result_rejects_unexpected_terminal_metadata(
    finalization_context,
):
    """Запрещает терминальные данные при отказе финализации."""
    with pytest.raises(
        ValueError,
        match="Rejected finalization cannot contain",
    ):
        ResearchFinalizationResultDTO(
            run_id=finalization_context.run_id,
            tenant_id=finalization_context.tenant_id,
            fence=finalization_context.fence,
            finalization_request_id=(finalization_context.finalization_request_id),
            status=FinalizationStatus.LEASE_LOST,
            run_status=ResearchStatus.SUCCEEDED,
        )
