from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final
from uuid import uuid4

from structlog.contextvars import (
    bind_contextvars,
    clear_contextvars,
    get_contextvars,
    reset_contextvars,
)

ALLOWED_CONTEXT_FIELDS: Final = frozenset(
    {
        "trace_id",
        "span_id",
        "correlation_id",
        "request_id",
        "tenant_id",
        "user_id",
        "run_id",
        "worker_id",
        "attempt",
        "fence",
        "node",
        "branch_id",
        "operation_id",
    }
)


def generate_correlation_id() -> str:
    """Генерирует идентификатор корреляции."""
    return str(uuid4())


def bind_log_context(**values: Any) -> None:
    """Добавляет разрешённые поля в текущий контекст логирования."""
    context = {
        key: value
        for key, value in values.items()
        if key in ALLOWED_CONTEXT_FIELDS and value is not None
    }

    bind_contextvars(**context)


def get_log_context() -> dict[str, Any]:
    """Возвращает текущий контекст логирования."""
    return {
        key: value
        for key, value in get_contextvars().items()
        if key in ALLOWED_CONTEXT_FIELDS
    }


def clear_log_context() -> None:
    """Очищает контекст текущей операции."""
    clear_contextvars()


@contextmanager
def logging_context(**values: Any) -> Iterator[None]:
    """Временно устанавливает контекст и восстанавливает его после выхода."""
    context = {
        key: value
        for key, value in values.items()
        if key in ALLOWED_CONTEXT_FIELDS and value is not None
    }

    tokens = bind_contextvars(**context)

    try:
        yield
    finally:
        reset_contextvars(**tokens)
