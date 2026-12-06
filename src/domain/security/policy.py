from src.domain.research.identity import ResearchIdentity
from src.domain.security.context import SecurityContext
from src.domain.security.enums import SecurityPermission
from src.domain.security.errors import (
    SecurityIdentityMismatchError,
    SecurityPermissionDeniedError,
    UnauthenticatedError,
)

BACKEND_PERMISSIONS: frozenset[SecurityPermission] = frozenset(
    {
        SecurityPermission.START_RESEARCH,
        SecurityPermission.GET_RESEARCH,
        SecurityPermission.CANCEL_RESEARCH,
        SecurityPermission.WATCH_RESEARCH,
    }
)


WORKER_PERMISSIONS: frozenset[SecurityPermission] = frozenset(
    {
        SecurityPermission.CLAIM_RESEARCH,
        SecurityPermission.HEARTBEAT,
        SecurityPermission.READ_EXECUTION_CONTEXT,
        SecurityPermission.WRITE_EXECUTION_ARTIFACTS,
        SecurityPermission.CONSUME_TOOL_BUDGET,
        SecurityPermission.MANAGE_LLM_BUDGET,
        SecurityPermission.COMPLETE_STEP,
        SecurityPermission.FINALIZE_RESEARCH,
    }
)


class SecurityPolicy:
    """Проверяет разрешения аутентифицированной стороны."""

    @staticmethod
    def require_context(
        context: SecurityContext | None,
    ) -> SecurityContext:
        """Требует наличие доверенного контекста."""
        if not isinstance(context, SecurityContext):
            raise UnauthenticatedError("Authentication is required")

        return context

    @classmethod
    def ensure_permission(
        cls,
        context: SecurityContext | None,
        permission: SecurityPermission,
    ) -> None:
        """Проверяет наличие разрешения на операцию."""
        trusted_context = cls.require_context(context)

        if not isinstance(
            permission,
            SecurityPermission,
        ):
            raise SecurityPermissionDeniedError("Unsupported permission")

        if trusted_context.service.is_backend:
            permissions = BACKEND_PERMISSIONS

        elif trusted_context.service.is_worker:
            permissions = WORKER_PERMISSIONS

        else:
            raise SecurityPermissionDeniedError("Unsupported service identity")

        if permission not in permissions:
            raise SecurityPermissionDeniedError("Operation is not permitted")

    @classmethod
    def require_research_identity(
        cls,
        context: SecurityContext | None,
    ) -> ResearchIdentity:
        """Возвращает подтверждённую identity пользователя."""
        trusted_context = cls.require_context(context)

        if not trusted_context.service.is_backend:
            raise SecurityPermissionDeniedError("User identity is unavailable")

        identity = trusted_context.research_identity

        if identity is None:
            raise SecurityPermissionDeniedError("User identity is unavailable")

        return identity

    @classmethod
    def ensure_research_identity(
        cls,
        context: SecurityContext | None,
        requested_identity: ResearchIdentity,
    ) -> ResearchIdentity:
        """Проверяет соответствие identity входного запроса."""
        trusted_identity = cls.require_research_identity(
            context,
        )

        if trusted_identity != requested_identity:
            raise SecurityIdentityMismatchError("Research identity mismatch")

        return trusted_identity

    @classmethod
    def require_worker_identity(
        cls,
        context: SecurityContext | None,
    ) -> str:
        """Возвращает подтверждённый идентификатор Worker."""
        trusted_context = cls.require_context(context)

        if not trusted_context.service.is_worker:
            raise SecurityPermissionDeniedError("Worker identity is unavailable")

        worker_id = trusted_context.worker_id

        if worker_id is None:
            raise SecurityPermissionDeniedError("Worker identity is unavailable")

        return worker_id

    @classmethod
    def ensure_worker_identity(
        cls,
        context: SecurityContext | None,
        requested_worker_id: str,
    ) -> str:
        """Проверяет Worker ID входного запроса."""
        trusted_worker_id = cls.require_worker_identity(
            context,
        )

        if trusted_worker_id != requested_worker_id:
            raise SecurityIdentityMismatchError("Worker identity mismatch")

        return trusted_worker_id
