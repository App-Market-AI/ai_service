from dataclasses import FrozenInstanceError

import grpc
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
from src.domain.research.identity import InvalidIdentityError
from src.domain.research.validation import ResearchValidationError
from src.presentation.grpc.mappers.error_mapping import (
    GrpcError,
    map_error,
)


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code"),
    [
        (
            InvalidArgumentError(),
            grpc.StatusCode.INVALID_ARGUMENT,
            ApplicationErrorCode.INVALID_ARGUMENT,
        ),
        (
            IdempotencyConflictError(),
            grpc.StatusCode.INVALID_ARGUMENT,
            ApplicationErrorCode.IDEMPOTENCY_CONFLICT,
        ),
        (
            UnauthenticatedError(),
            grpc.StatusCode.UNAUTHENTICATED,
            ApplicationErrorCode.UNAUTHENTICATED,
        ),
        (
            PermissionDeniedError(),
            grpc.StatusCode.PERMISSION_DENIED,
            ApplicationErrorCode.PERMISSION_DENIED,
        ),
        (
            ResearchNotFoundError(),
            grpc.StatusCode.NOT_FOUND,
            ApplicationErrorCode.RESEARCH_NOT_FOUND,
        ),
        (
            AlreadyExistsError(),
            grpc.StatusCode.ALREADY_EXISTS,
            ApplicationErrorCode.ALREADY_EXISTS,
        ),
        (
            ResourceExhaustedError(),
            grpc.StatusCode.RESOURCE_EXHAUSTED,
            ApplicationErrorCode.RESOURCE_EXHAUSTED,
        ),
        (
            ServiceUnavailableError(),
            grpc.StatusCode.UNAVAILABLE,
            ApplicationErrorCode.SERVICE_UNAVAILABLE,
        ),
        (
            DeadlineExceededError(),
            grpc.StatusCode.DEADLINE_EXCEEDED,
            ApplicationErrorCode.DEADLINE_EXCEEDED,
        ),
        (
            FailedPreconditionError(),
            grpc.StatusCode.FAILED_PRECONDITION,
            ApplicationErrorCode.FAILED_PRECONDITION,
        ),
        (
            InternalError(),
            grpc.StatusCode.INTERNAL,
            ApplicationErrorCode.INTERNAL_ERROR,
        ),
        (
            TimeoutError(),
            grpc.StatusCode.DEADLINE_EXCEEDED,
            ApplicationErrorCode.DEADLINE_EXCEEDED,
        ),
    ],
)
def test_application_error_mapping(
    error,
    expected_status,
    expected_code,
):
    """Проверяет mapping прикладных исключений."""
    result = map_error(error)

    assert result.status_code == expected_status
    assert result.error_code == expected_code
    assert result.message


@pytest.mark.parametrize(
    "field_name",
    [
        "tenant_id",
        "user_id",
        "request_id",
        "run_id",
    ],
)
def test_identity_error_mapping(field_name):
    """Проверяет безопасное сообщение ошибки identity."""
    result = map_error(InvalidIdentityError(field_name))

    assert result.status_code == grpc.StatusCode.INVALID_ARGUMENT

    assert result.error_code == ApplicationErrorCode.INVALID_IDENTITY

    assert result.message == f"Invalid {field_name}"


def test_validation_error_mapping():
    """Проверяет mapping ошибки валидации C-03."""
    result = map_error(
        ResearchValidationError(
            "query",
            "must not be empty",
        )
    )

    assert result.status_code == grpc.StatusCode.INVALID_ARGUMENT

    assert result.message == ("Invalid query: must not be empty")


def test_identity_field_is_sanitized():
    """Проверяет защиту от утечки через имя поля."""
    result = map_error(InvalidIdentityError("password=secret-password"))

    assert result.message == "Invalid identity"

    assert "secret-password" not in result.message


def test_validation_reason_is_sanitized():
    """Проверяет защиту от утечки через описание ошибки."""
    result = map_error(
        ResearchValidationError(
            "query",
            "password=secret-password",
        )
    )

    assert result.message == "Invalid query: invalid value"


def test_validation_field_is_sanitized():
    """Проверяет отклонение произвольного имени поля."""
    result = map_error(
        ResearchValidationError(
            "postgresql://admin:secret@database",
            "must not be empty",
        )
    )

    assert result.message == ("Invalid request: must not be empty")


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("password=secret"),
        ValueError("Invalid API key: sk-secret"),
        KeyError("private-data"),
        Exception("SELECT * FROM users"),
        ApplicationError("Internal implementation details"),
    ],
)
def test_unknown_error_mapping(error):
    """Проверяет безопасное преобразование неизвестных ошибок."""
    result = map_error(error)

    assert result.status_code == grpc.StatusCode.INTERNAL

    assert result.error_code == ApplicationErrorCode.INTERNAL_ERROR

    assert result.message == "Internal service error"

    assert result.retry_after_seconds is None


@pytest.mark.parametrize(
    "error",
    [
        InvalidArgumentError("secret-password"),
        ResearchNotFoundError("private tenant 999"),
        InternalError("SELECT * FROM users"),
        ServiceUnavailableError("postgresql://admin:secret@database"),
    ],
)
def test_internal_message_is_not_exposed(error):
    """Проверяет сокрытие исходных сообщений исключений."""
    result = map_error(error)

    assert str(error) not in result.message


def test_resource_exhausted_retry_after():
    """Проверяет передачу времени повторной попытки."""
    result = map_error(
        ResourceExhaustedError(
            retry_after_seconds=5,
        )
    )

    assert result.retry_after_seconds == 5

    assert dict(result.trailing_metadata()) == {
        "x-error-code": "resource_exhausted",
        "retry-after": "5",
    }


def test_unavailable_retry_after():
    """Проверяет retry-after недоступного сервиса."""
    result = map_error(
        ServiceUnavailableError(
            retry_after_seconds=3,
        )
    )

    assert dict(result.trailing_metadata()) == {
        "x-error-code": "service_unavailable",
        "retry-after": "3",
    }


def test_missing_retry_after():
    """Проверяет отсутствие необязательных metadata."""
    result = map_error(ResearchNotFoundError())

    assert dict(result.trailing_metadata()) == {
        "x-error-code": "research_not_found",
    }


def test_mapping_subclass():
    """Проверяет поддержку специализированных исключений."""

    class TenantCapacityExceededError(ResourceExhaustedError):
        """Ошибка исчерпания capacity tenant."""

    result = map_error(
        TenantCapacityExceededError(
            retry_after_seconds=2,
        )
    )

    assert result.status_code == grpc.StatusCode.RESOURCE_EXHAUSTED

    assert result.retry_after_seconds == 2


def test_grpc_error_is_immutable():
    """Проверяет неизменяемость публичного описания ошибки."""
    error = GrpcError(
        status_code=grpc.StatusCode.INTERNAL,
        error_code=ApplicationErrorCode.INTERNAL_ERROR,
        message="Internal service error",
    )

    with pytest.raises(FrozenInstanceError):
        error.message = "Changed message"


def test_idempotency_conflict_contract():
    """Проверяет семантику идемпотентности ТЗ v1.1."""
    result = map_error(IdempotencyConflictError())

    assert result.status_code == grpc.StatusCode.INVALID_ARGUMENT

    assert result.error_code.value == "idempotency_conflict"
