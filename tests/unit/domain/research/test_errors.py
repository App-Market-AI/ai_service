import pytest

from src.domain.research.errors import (
    AlreadyExistsError,
    ApplicationError,
    ApplicationErrorCode,
    DeadlineExceededError,
    FailedPreconditionError,
    IdempotencyConflictError,
    InternalError,
    InvalidArgumentError,
    PermissionDeniedError,
    ResearchNotFoundError,
    ResourceExhaustedError,
    ServiceUnavailableError,
    UnauthenticatedError,
)


@pytest.mark.parametrize(
    ("error_class", "expected_code"),
    [
        (
            InvalidArgumentError,
            ApplicationErrorCode.INVALID_ARGUMENT,
        ),
        (
            IdempotencyConflictError,
            ApplicationErrorCode.IDEMPOTENCY_CONFLICT,
        ),
        (
            UnauthenticatedError,
            ApplicationErrorCode.UNAUTHENTICATED,
        ),
        (
            PermissionDeniedError,
            ApplicationErrorCode.PERMISSION_DENIED,
        ),
        (
            ResearchNotFoundError,
            ApplicationErrorCode.RESEARCH_NOT_FOUND,
        ),
        (
            AlreadyExistsError,
            ApplicationErrorCode.ALREADY_EXISTS,
        ),
        (
            ResourceExhaustedError,
            ApplicationErrorCode.RESOURCE_EXHAUSTED,
        ),
        (
            ServiceUnavailableError,
            ApplicationErrorCode.SERVICE_UNAVAILABLE,
        ),
        (
            DeadlineExceededError,
            ApplicationErrorCode.DEADLINE_EXCEEDED,
        ),
        (
            FailedPreconditionError,
            ApplicationErrorCode.FAILED_PRECONDITION,
        ),
        (
            InternalError,
            ApplicationErrorCode.INTERNAL_ERROR,
        ),
    ],
)
def test_application_error_codes(
    error_class,
    expected_code,
):
    """Проверяет стабильные машинные коды исключений."""
    error = error_class()

    assert isinstance(error, ApplicationError)
    assert error.code == expected_code


@pytest.mark.parametrize(
    "error_class",
    [
        ResourceExhaustedError,
        ServiceUnavailableError,
    ],
)
@pytest.mark.parametrize(
    "retry_after",
    [
        None,
        1,
        5,
        60,
        3600,
    ],
)
def test_valid_retry_after(
    error_class,
    retry_after,
):
    """Проверяет допустимые значения retry-after."""
    error = error_class(
        retry_after_seconds=retry_after,
    )

    assert error.retry_after_seconds == retry_after


@pytest.mark.parametrize(
    "error_class",
    [
        ResourceExhaustedError,
        ServiceUnavailableError,
    ],
)
@pytest.mark.parametrize(
    "retry_after",
    [
        -1,
        0,
        3601,
        True,
        1.5,
        "5",
    ],
)
def test_invalid_retry_after(
    error_class,
    retry_after,
):
    """Проверяет отклонение некорректного retry-after."""
    with pytest.raises(ValueError):
        error_class(
            retry_after_seconds=retry_after,
        )


def test_internal_error_message():
    """Проверяет сохранение внутреннего сообщения исключения."""
    error = InternalError("Internal database failure")

    assert str(error) == "Internal database failure"
