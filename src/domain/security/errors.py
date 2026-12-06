from src.domain.security.enums import SecurityErrorCode


class SecurityError(RuntimeError):
    """Базовая ошибка безопасности."""

    code: SecurityErrorCode


class UnauthenticatedError(SecurityError):
    """Отсутствует подтверждённая аутентификация."""

    code = SecurityErrorCode.UNAUTHENTICATED


class SecurityPermissionDeniedError(SecurityError):
    """Недостаточно разрешений для выполнения операции."""

    code = SecurityErrorCode.PERMISSION_DENIED


class SecurityIdentityMismatchError(SecurityError):
    """Идентификаторы запроса не соответствуют контексту."""

    code = SecurityErrorCode.IDENTITY_MISMATCH


class InvalidSecurityContextError(SecurityError):
    """Некорректный контекст безопасности."""

    code = SecurityErrorCode.INVALID_SECURITY_CONTEXT
