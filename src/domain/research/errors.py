from enum import StrEnum


class ApplicationErrorCode(StrEnum):
    """Стабильные машинные коды прикладных ошибок."""

    INVALID_ARGUMENT = "invalid_argument"

    INVALID_IDENTITY = "invalid_identity"

    VALIDATION_ERROR = "validation_error"

    IDEMPOTENCY_CONFLICT = "idempotency_conflict"

    UNAUTHENTICATED = "unauthenticated"

    PERMISSION_DENIED = "permission_denied"

    RESEARCH_NOT_FOUND = "research_not_found"

    ALREADY_EXISTS = "already_exists"

    RESOURCE_EXHAUSTED = "resource_exhausted"

    SERVICE_UNAVAILABLE = "service_unavailable"

    DEADLINE_EXCEEDED = "deadline_exceeded"

    FAILED_PRECONDITION = "failed_precondition"

    INTERNAL_ERROR = "internal_error"


class ApplicationError(Exception):
    """Базовая ошибка прикладной операции."""

    code = ApplicationErrorCode.INTERNAL_ERROR


class InvalidArgumentError(ApplicationError):
    """Переданы некорректные аргументы операции."""

    code = ApplicationErrorCode.INVALID_ARGUMENT


class IdempotencyConflictError(ApplicationError):
    """Ключ идемпотентности связан с другим payload."""

    code = ApplicationErrorCode.IDEMPOTENCY_CONFLICT


class UnauthenticatedError(ApplicationError):
    """Не подтверждена identity вызывающей стороны."""

    code = ApplicationErrorCode.UNAUTHENTICATED


class PermissionDeniedError(ApplicationError):
    """Вызывающей стороне запрещена операция."""

    code = ApplicationErrorCode.PERMISSION_DENIED


class ResearchNotFoundError(ApplicationError):
    """Исследование отсутствует или недоступно пользователю."""

    code = ApplicationErrorCode.RESEARCH_NOT_FOUND


class AlreadyExistsError(ApplicationError):
    """Запрашиваемый ресурс уже существует."""

    code = ApplicationErrorCode.ALREADY_EXISTS


class ResourceExhaustedError(ApplicationError):
    """Исчерпана доступная ёмкость сервиса."""

    code = ApplicationErrorCode.RESOURCE_EXHAUSTED

    def __init__(
        self,
        message: str = "Resource exhausted",
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        if retry_after_seconds is not None and (
            type(retry_after_seconds) is not int or not 1 <= retry_after_seconds <= 3600
        ):
            raise ValueError("Invalid retry_after_seconds")

        self.retry_after_seconds = retry_after_seconds

        super().__init__(message)


class ServiceUnavailableError(ApplicationError):
    """Временно недоступна обязательная зависимость."""

    code = ApplicationErrorCode.SERVICE_UNAVAILABLE

    def __init__(
        self,
        message: str = "Service unavailable",
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        if retry_after_seconds is not None and (
            type(retry_after_seconds) is not int or not 1 <= retry_after_seconds <= 3600
        ):
            raise ValueError("Invalid retry_after_seconds")

        self.retry_after_seconds = retry_after_seconds

        super().__init__(message)


class DeadlineExceededError(ApplicationError):
    """Истёк допустимый срок прикладной операции."""

    code = ApplicationErrorCode.DEADLINE_EXCEEDED


class FailedPreconditionError(ApplicationError):
    """Не выполнены обязательные условия операции."""

    code = ApplicationErrorCode.FAILED_PRECONDITION


class InternalError(ApplicationError):
    """Внутренняя ошибка прикладной операции."""

    code = ApplicationErrorCode.INTERNAL_ERROR
