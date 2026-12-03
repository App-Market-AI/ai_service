from itertools import product

import pytest

from src.domain.research import (
    InvalidResearchStateError,
    InvalidResearchTransitionError,
    ResearchErrorCode,
    ResearchStateMachine,
    ResearchStatus,
    ResearchTransition,
    ResultKind,
)

EXPECTED_TRANSITIONS = {
    (
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
        ResearchTransition.CLAIM,
    ),
    (
        ResearchStatus.ACCEPTED,
        ResearchStatus.CANCELLED,
        ResearchTransition.CANCEL,
    ),
    (
        ResearchStatus.ACCEPTED,
        ResearchStatus.FAILED,
        ResearchTransition.EXPIRE,
    ),
    (
        ResearchStatus.RUNNING,
        ResearchStatus.SUCCEEDED,
        ResearchTransition.COMPLETE,
    ),
    (
        ResearchStatus.RUNNING,
        ResearchStatus.FAILED,
        ResearchTransition.FAIL,
    ),
    (
        ResearchStatus.RUNNING,
        ResearchStatus.FAILED,
        ResearchTransition.EXPIRE,
    ),
    (
        ResearchStatus.RUNNING,
        ResearchStatus.CANCELLED,
        ResearchTransition.CANCEL,
    ),
    (
        ResearchStatus.RUNNING,
        ResearchStatus.ACCEPTED,
        ResearchTransition.RECOVER,
    ),
}


@pytest.mark.parametrize(
    ("current_status", "target_status", "reason"),
    list(
        product(
            ResearchStatus,
            ResearchStatus,
            ResearchTransition,
        )
    ),
)
def test_all_state_transitions(
    current_status: ResearchStatus,
    target_status: ResearchStatus,
    reason: ResearchTransition,
):
    """Проверяет все комбинации переходов между статусами."""
    expected = (
        current_status,
        target_status,
        reason,
    ) in EXPECTED_TRANSITIONS

    actual = ResearchStateMachine.can_transition(
        current_status=current_status,
        target_status=target_status,
        reason=reason,
    )

    assert actual is expected

    if expected:
        ResearchStateMachine.validate_transition(
            current_status=current_status,
            target_status=target_status,
            reason=reason,
        )
    else:
        with pytest.raises(
            InvalidResearchTransitionError,
        ):
            ResearchStateMachine.validate_transition(
                current_status=current_status,
                target_status=target_status,
                reason=reason,
            )


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (ResearchStatus.ACCEPTED, False),
        (ResearchStatus.RUNNING, False),
        (ResearchStatus.SUCCEEDED, True),
        (ResearchStatus.FAILED, True),
        (ResearchStatus.CANCELLED, True),
    ],
)
def test_terminal_status(
    status: ResearchStatus,
    expected: bool,
):
    """Проверяет определение терминального статуса."""
    assert status.is_terminal is expected


@pytest.mark.parametrize(
    "result_kind",
    list(ResultKind),
)
def test_succeeded_requires_valid_result_kind(
    result_kind: ResultKind,
):
    """Проверяет все типы успешного результата."""
    ResearchStateMachine.validate_result(
        status=ResearchStatus.SUCCEEDED,
        result_kind=result_kind,
    )


def test_succeeded_without_result_kind():
    """Успешный результат без ResultKind запрещён."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=ResearchStatus.SUCCEEDED,
        )


def test_succeeded_with_error_code():
    """Успешное исследование не может содержать ErrorCode."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=ResearchStatus.SUCCEEDED,
            result_kind=ResultKind.FULL,
            error_code=ResearchErrorCode.INTERNAL_ERROR,
        )


@pytest.mark.parametrize(
    "error_code",
    list(ResearchErrorCode),
)
def test_failed_with_valid_error_code(
    error_code: ResearchErrorCode,
):
    """Проверяет все причины неуспешного завершения."""
    ResearchStateMachine.validate_result(
        status=ResearchStatus.FAILED,
        error_code=error_code,
    )


def test_failed_without_error_code():
    """Неуспешное исследование требует ErrorCode."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=ResearchStatus.FAILED,
        )


def test_failed_with_result_kind():
    """Неуспешное исследование не содержит ResultKind."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=ResearchStatus.FAILED,
            error_code=ResearchErrorCode.INTERNAL_ERROR,
            result_kind=ResultKind.PARTIAL,
        )


@pytest.mark.parametrize(
    "status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
        ResearchStatus.CANCELLED,
    ],
)
def test_status_without_result_and_error(
    status: ResearchStatus,
):
    """Проверяет состояния без результата и ошибки."""
    ResearchStateMachine.validate_result(
        status=status,
    )


@pytest.mark.parametrize(
    "status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
        ResearchStatus.CANCELLED,
    ],
)
@pytest.mark.parametrize(
    "result_kind",
    list(ResultKind),
)
def test_status_cannot_contain_result_kind(
    status: ResearchStatus,
    result_kind: ResultKind,
):
    """Проверяет запрет результата для неподходящих статусов."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=status,
            result_kind=result_kind,
        )


@pytest.mark.parametrize(
    "status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
        ResearchStatus.CANCELLED,
    ],
)
@pytest.mark.parametrize(
    "error_code",
    list(ResearchErrorCode),
)
def test_status_cannot_contain_error_code(
    status: ResearchStatus,
    error_code: ResearchErrorCode,
):
    """Проверяет запрет ошибки для неподходящих статусов."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=status,
            error_code=error_code,
        )


def test_invalid_result_kind():
    """Проверяет отклонение неизвестного типа результата."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=ResearchStatus.SUCCEEDED,
            result_kind="unknown",  # type: ignore[arg-type]
        )


def test_invalid_error_code():
    """Проверяет отклонение неизвестного кода ошибки."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_result(
            status=ResearchStatus.FAILED,
            error_code="unknown",  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "current_status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
    ],
)
def test_research_expiration(
    current_status: ResearchStatus,
):
    """Проверяет завершение исследования по дедлайну."""
    ResearchStateMachine.validate_status_change(
        current_status=current_status,
        target_status=ResearchStatus.FAILED,
        reason=ResearchTransition.EXPIRE,
        error_code=ResearchErrorCode.DEADLINE_EXCEEDED,
    )


def test_expiration_requires_deadline_error():
    """Истечение дедлайна требует соответствующего кода ошибки."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_status_change(
            current_status=ResearchStatus.RUNNING,
            target_status=ResearchStatus.FAILED,
            reason=ResearchTransition.EXPIRE,
            error_code=ResearchErrorCode.INTERNAL_ERROR,
        )


def test_deadline_error_requires_expiration():
    """Ошибка дедлайна требует перехода EXPIRE."""
    with pytest.raises(
        InvalidResearchStateError,
    ):
        ResearchStateMachine.validate_status_change(
            current_status=ResearchStatus.RUNNING,
            target_status=ResearchStatus.FAILED,
            reason=ResearchTransition.FAIL,
            error_code=ResearchErrorCode.DEADLINE_EXCEEDED,
        )


def test_successful_research_lifecycle():
    """Проверяет полный успешный жизненный цикл."""
    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.ACCEPTED,
        target_status=ResearchStatus.RUNNING,
        reason=ResearchTransition.CLAIM,
    )

    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.RUNNING,
        target_status=ResearchStatus.SUCCEEDED,
        reason=ResearchTransition.COMPLETE,
        result_kind=ResultKind.FULL,
    )


def test_recovered_research_lifecycle():
    """Проверяет жизненный цикл с восстановлением исследования."""
    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.ACCEPTED,
        target_status=ResearchStatus.RUNNING,
        reason=ResearchTransition.CLAIM,
    )

    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.RUNNING,
        target_status=ResearchStatus.ACCEPTED,
        reason=ResearchTransition.RECOVER,
    )

    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.ACCEPTED,
        target_status=ResearchStatus.RUNNING,
        reason=ResearchTransition.CLAIM,
    )

    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.RUNNING,
        target_status=ResearchStatus.SUCCEEDED,
        reason=ResearchTransition.COMPLETE,
        result_kind=ResultKind.PARTIAL,
    )


@pytest.mark.parametrize(
    "current_status",
    [
        ResearchStatus.ACCEPTED,
        ResearchStatus.RUNNING,
    ],
)
def test_cancel_research(
    current_status: ResearchStatus,
):
    """Проверяет отмену ожидающего и выполняемого исследования."""
    ResearchStateMachine.validate_status_change(
        current_status=current_status,
        target_status=ResearchStatus.CANCELLED,
        reason=ResearchTransition.CANCEL,
    )


def test_failed_research_cannot_restart():
    """Завершённое ошибкой исследование нельзя перезапустить."""
    with pytest.raises(
        InvalidResearchTransitionError,
    ):
        ResearchStateMachine.validate_status_change(
            current_status=ResearchStatus.FAILED,
            target_status=ResearchStatus.ACCEPTED,
            reason=ResearchTransition.RECOVER,
        )


def test_no_data_is_successful_result():
    """Отсутствие данных является успешным результатом."""
    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.RUNNING,
        target_status=ResearchStatus.SUCCEEDED,
        reason=ResearchTransition.COMPLETE,
        result_kind=ResultKind.NO_DATA,
    )


def test_analytics_unavailable_is_failure():
    """Недоступность Analytics является технической ошибкой."""
    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.RUNNING,
        target_status=ResearchStatus.FAILED,
        reason=ResearchTransition.FAIL,
        error_code=ResearchErrorCode.ANALYTICS_UNAVAILABLE,
    )


def test_unknown_llm_operation_is_failure():
    """Проверяет завершение при неизвестном исходе LLM-операции."""
    ResearchStateMachine.validate_status_change(
        current_status=ResearchStatus.RUNNING,
        target_status=ResearchStatus.FAILED,
        reason=ResearchTransition.FAIL,
        error_code=ResearchErrorCode.LLM_OUTCOME_UNKNOWN,
    )
