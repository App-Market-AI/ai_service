from enum import StrEnum


class ResearchStatus(StrEnum):
    """Статус выполнения исследования."""

    ACCEPTED = "accepted"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        """Проверяет, является ли статус терминальным."""
        return self in {
            ResearchStatus.SUCCEEDED,
            ResearchStatus.FAILED,
            ResearchStatus.CANCELLED,
        }


class ResultKind(StrEnum):
    """Тип успешного результата исследования."""

    FULL = "full"
    PARTIAL = "partial"
    NO_DATA = "no_data"
    OUT_OF_SCOPE = "out_of_scope"
    CLARIFY = "clarify"


class ResearchErrorCode(StrEnum):
    """Причина неуспешного завершения исследования."""

    BUDGET_EXHAUSTED = "budget_exhausted"

    TOOL_LIMIT_EXHAUSTED = "tool_limit_exhausted"

    DEADLINE_EXCEEDED = "deadline_exceeded"

    ANALYTICS_UNAVAILABLE = "analytics_unavailable"

    LLM_UNAVAILABLE = "llm_unavailable"

    LLM_OUTCOME_UNKNOWN = "llm_outcome_unknown"

    WORKER_LOST = "worker_lost"

    REVIEWER_REJECTED = "reviewer_rejected"

    INTERNAL_ERROR = "internal_error"


class ResearchTransition(StrEnum):
    """Причина изменения статуса исследования."""

    CLAIM = "claim"

    COMPLETE = "complete"

    FAIL = "fail"

    CANCEL = "cancel"

    RECOVER = "recover"

    EXPIRE = "expire"
