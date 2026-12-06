from enum import StrEnum


class ServiceKind(StrEnum):
    """Тип аутентифицированного микросервиса."""

    BACKEND = "backend_service"

    AI_WORKER = "ai_worker_service"


class SecurityPermission(StrEnum):
    """Разрешённые операции AI Service."""

    START_RESEARCH = "research.start"

    GET_RESEARCH = "research.get"

    CANCEL_RESEARCH = "research.cancel"

    WATCH_RESEARCH = "research.watch"

    CLAIM_RESEARCH = "execution.claim"

    HEARTBEAT = "execution.heartbeat"

    READ_EXECUTION_CONTEXT = "execution.context.read"

    WRITE_EXECUTION_ARTIFACTS = "execution.artifacts.write"

    CONSUME_TOOL_BUDGET = "execution.tool_budget.consume"

    MANAGE_LLM_BUDGET = "execution.llm_budget.manage"

    COMPLETE_STEP = "execution.step.complete"

    FINALIZE_RESEARCH = "execution.finalize"


class SecurityErrorCode(StrEnum):
    """Коды ошибок безопасности."""

    UNAUTHENTICATED = "unauthenticated"

    PERMISSION_DENIED = "permission_denied"

    IDENTITY_MISMATCH = "identity_mismatch"

    INVALID_SECURITY_CONTEXT = "invalid_security_context"
