from dataclasses import replace
from uuid import uuid4

import pytest

from src.application.schemas.research_finalization import (
    CompleteResearchDTO,
    FailResearchDTO,
    ResearchFinalizationContextDTO,
)
from src.application.services.finalization_request_hash import (
    calculate_finalization_request_hash,
)
from src.domain.research.enums import (
    ResearchErrorCode,
    ResultKind,
)


@pytest.fixture
def complete_request():
    """Создаёт команду для проверки идемпотентности."""
    return CompleteResearchDTO(
        context=ResearchFinalizationContextDTO(
            worker_id="worker-test",
            run_id=uuid4(),
            tenant_id=100,
            fence=5,
            finalization_request_id=uuid4(),
        ),
        result_kind=ResultKind.FULL,
        result_json='{"answer":"Research completed"}',
        result_schema_version=1,
        warnings=("WARNING_A",),
    )


def test_hash_is_deterministic(
    complete_request,
):
    """Возвращает стабильный SHA-256 hash команды."""
    first = calculate_finalization_request_hash(
        complete_request,
    )

    second = calculate_finalization_request_hash(
        complete_request,
    )

    assert first == second

    assert len(first) == 32


def test_hash_ignores_json_key_order(
    complete_request,
):
    """Не зависит от порядка ключей итогового JSON."""
    first = replace(
        complete_request,
        result_json='{"a": 1, "b": 2}',
    )

    second = replace(
        complete_request,
        result_json='{"b": 2, "a": 1}',
    )

    assert calculate_finalization_request_hash(
        first
    ) == calculate_finalization_request_hash(second)


def test_hash_ignores_warning_order(
    complete_request,
):
    """Не зависит от порядка кодов предупреждений."""
    first = replace(
        complete_request,
        warnings=("WARNING_A", "WARNING_B"),
    )

    second = replace(
        complete_request,
        warnings=("WARNING_B", "WARNING_A"),
    )

    assert calculate_finalization_request_hash(
        first
    ) == calculate_finalization_request_hash(second)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("result_kind", ResultKind.PARTIAL),
        ("result_json", '{"answer":"Different result"}'),
        ("result_schema_version", 2),
        ("warnings", ("WARNING_B",)),
    ],
)
def test_hash_detects_payload_changes(
    complete_request,
    field,
    value,
):
    """Обнаруживает изменение содержимого команды."""
    changed = replace(
        complete_request,
        **{field: value},
    )

    assert calculate_finalization_request_hash(
        complete_request,
    ) != calculate_finalization_request_hash(
        changed,
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("worker_id", "foreign-worker"),
        ("tenant_id", 200),
        ("run_id", uuid4()),
        ("fence", 6),
    ],
)
def test_hash_detects_identity_changes(
    complete_request,
    field,
    value,
):
    """Обнаруживает изменение identity поколения."""
    changed_context = replace(
        complete_request.context,
        **{field: value},
    )

    changed_request = replace(
        complete_request,
        context=changed_context,
    )

    assert calculate_finalization_request_hash(
        complete_request,
    ) != calculate_finalization_request_hash(
        changed_request,
    )


def test_hash_distinguishes_complete_and_fail(
    complete_request,
):
    """Разделяет успешную финализацию и завершение с ошибкой."""
    failed_request = FailResearchDTO(
        context=complete_request.context,
        error_code=ResearchErrorCode.INTERNAL_ERROR,
    )

    assert calculate_finalization_request_hash(
        complete_request,
    ) != calculate_finalization_request_hash(
        failed_request,
    )


def test_hash_detects_error_code_changes(
    complete_request,
):
    """Обнаруживает изменение причины ошибки."""
    first = FailResearchDTO(
        context=complete_request.context,
        error_code=ResearchErrorCode.INTERNAL_ERROR,
    )

    second = FailResearchDTO(
        context=complete_request.context,
        error_code=ResearchErrorCode.LLM_UNAVAILABLE,
    )

    assert calculate_finalization_request_hash(
        first
    ) != calculate_finalization_request_hash(second)


def test_hash_excludes_command_identifier(
    complete_request,
):
    """Не включает ключ идемпотентности в hash содержимого."""
    changed_context = replace(
        complete_request.context,
        finalization_request_id=uuid4(),
    )

    changed_request = replace(
        complete_request,
        context=changed_context,
    )

    assert calculate_finalization_request_hash(
        complete_request,
    ) == calculate_finalization_request_hash(
        changed_request,
    )
