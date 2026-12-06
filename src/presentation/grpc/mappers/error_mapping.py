from dataclasses import dataclass
from typing import Final

import grpc
from src.domain.research.errors import (
    AlreadyExistsError,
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
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    SecurityPermissionDeniedError,
)
from src.domain.security.errors import (
    UnauthenticatedError as ServiceUnauthenticatedError,
)


@dataclass(frozen=True, slots=True)
class GrpcError:
    """Безопасное представление публичной ошибки gRPC."""

    status_code: grpc.StatusCode

    error_code: ApplicationErrorCode

    message: str

    retry_after_seconds: int | None = None

    def trailing_metadata(self) -> tuple[tuple[str, str], ...]:
        """Формирует безопасные trailing metadata."""
        metadata = [
            (
                "x-error-code",
                self.error_code.value,
            ),
        ]

        if self.retry_after_seconds is not None:
            metadata.append(
                (
                    "retry-after",
                    str(self.retry_after_seconds),
                )
            )

        return tuple(metadata)


SAFE_IDENTITY_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "tenant_id",
        "user_id",
        "request_id",
        "run_id",
        "request",
    }
)


SAFE_VALIDATION_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "request_id",
        "run_id",
        "identity",
        "query",
        "limits",
        "max_cost_usd",
        "max_tool_calls",
        "deadline_seconds",
        "max_total_tokens",
        "after_seq",
    }
)


SAFE_VALIDATION_REASONS: Final[frozenset[str]] = frozenset(
    {
        "must be an integer",
        "value is out of range",
        "must be a UUID",
        "nil UUID is not allowed",
        "must be a decimal string",
        "invalid decimal format",
        "invalid decimal value",
        "must be Decimal",
        "must be finite",
        "must not be negative",
        "maximum decimal precision is 9",
        "must be a string",
        "maximum length exceeded",
        "null character is not allowed",
        "invalid Unicode content",
        "must not be empty",
        "hard limit exceeded",
        "invalid research identity",
        "invalid research limits",
    }
)


_ERROR_MAPPING: Final[
    dict[
        type[Exception],
        tuple[
            grpc.StatusCode,
            ApplicationErrorCode,
            str,
        ],
    ]
] = {
    InvalidArgumentError: (
        grpc.StatusCode.INVALID_ARGUMENT,
        ApplicationErrorCode.INVALID_ARGUMENT,
        "Invalid request",
    ),
    IdempotencyConflictError: (
        grpc.StatusCode.INVALID_ARGUMENT,
        ApplicationErrorCode.IDEMPOTENCY_CONFLICT,
        "Request ID is associated with a different payload",
    ),
    UnauthenticatedError: (
        grpc.StatusCode.UNAUTHENTICATED,
        ApplicationErrorCode.UNAUTHENTICATED,
        "Authentication required",
    ),
    PermissionDeniedError: (
        grpc.StatusCode.PERMISSION_DENIED,
        ApplicationErrorCode.PERMISSION_DENIED,
        "Permission denied",
    ),
    ResearchNotFoundError: (
        grpc.StatusCode.NOT_FOUND,
        ApplicationErrorCode.RESEARCH_NOT_FOUND,
        "Research run not found",
    ),
    AlreadyExistsError: (
        grpc.StatusCode.ALREADY_EXISTS,
        ApplicationErrorCode.ALREADY_EXISTS,
        "Resource already exists",
    ),
    ResourceExhaustedError: (
        grpc.StatusCode.RESOURCE_EXHAUSTED,
        ApplicationErrorCode.RESOURCE_EXHAUSTED,
        "Service capacity exhausted",
    ),
    ServiceUnavailableError: (
        grpc.StatusCode.UNAVAILABLE,
        ApplicationErrorCode.SERVICE_UNAVAILABLE,
        "Service temporarily unavailable",
    ),
    DeadlineExceededError: (
        grpc.StatusCode.DEADLINE_EXCEEDED,
        ApplicationErrorCode.DEADLINE_EXCEEDED,
        "Operation deadline exceeded",
    ),
    FailedPreconditionError: (
        grpc.StatusCode.FAILED_PRECONDITION,
        ApplicationErrorCode.FAILED_PRECONDITION,
        "Operation precondition failed",
    ),
    InternalError: (
        grpc.StatusCode.INTERNAL,
        ApplicationErrorCode.INTERNAL_ERROR,
        "Internal service error",
    ),
    ServiceUnauthenticatedError: (
        grpc.StatusCode.UNAUTHENTICATED,
        ApplicationErrorCode.UNAUTHENTICATED,
        "Authentication required",
    ),
    SecurityPermissionDeniedError: (
        grpc.StatusCode.PERMISSION_DENIED,
        ApplicationErrorCode.PERMISSION_DENIED,
        "Permission denied",
    ),
    SecurityIdentityMismatchError: (
        grpc.StatusCode.PERMISSION_DENIED,
        ApplicationErrorCode.PERMISSION_DENIED,
        "Permission denied",
    ),
}


def _map_identity_error(
    error: InvalidIdentityError,
) -> GrpcError:
    """Формирует безопасное описание ошибки identity."""
    field_name = (
        error.field_name if error.field_name in SAFE_IDENTITY_FIELDS else "identity"
    )

    return GrpcError(
        status_code=grpc.StatusCode.INVALID_ARGUMENT,
        error_code=ApplicationErrorCode.INVALID_IDENTITY,
        message=f"Invalid {field_name}",
    )


def _map_validation_error(
    error: ResearchValidationError,
) -> GrpcError:
    """Формирует безопасное описание ошибки валидации."""
    field_name = (
        error.field_name if error.field_name in SAFE_VALIDATION_FIELDS else "request"
    )

    reason = (
        error.reason if error.reason in SAFE_VALIDATION_REASONS else "invalid value"
    )

    return GrpcError(
        status_code=grpc.StatusCode.INVALID_ARGUMENT,
        error_code=ApplicationErrorCode.VALIDATION_ERROR,
        message=f"Invalid {field_name}: {reason}",
    )


def map_error(error: Exception) -> GrpcError:
    """Преобразует прикладную ошибку в безопасную gRPC ошибку."""
    if isinstance(error, InvalidIdentityError):
        return _map_identity_error(error)

    if isinstance(error, ResearchValidationError):
        return _map_validation_error(error)

    if isinstance(error, TimeoutError):
        return GrpcError(
            status_code=grpc.StatusCode.DEADLINE_EXCEEDED,
            error_code=ApplicationErrorCode.DEADLINE_EXCEEDED,
            message="Operation deadline exceeded",
        )

    for error_type, mapping in _ERROR_MAPPING.items():
        if not isinstance(error, error_type):
            continue

        status_code, error_code, message = mapping

        retry_after_seconds = (
            error.retry_after_seconds
            if isinstance(
                error,
                (
                    ResourceExhaustedError,
                    ServiceUnavailableError,
                ),
            )
            else None
        )

        return GrpcError(
            status_code=status_code,
            error_code=error_code,
            message=message,
            retry_after_seconds=retry_after_seconds,
        )

    # Неизвестные исключения никогда не раскрывают
    # внутреннее сообщение или stack trace.
    return GrpcError(
        status_code=grpc.StatusCode.INTERNAL,
        error_code=ApplicationErrorCode.INTERNAL_ERROR,
        message="Internal service error",
    )
