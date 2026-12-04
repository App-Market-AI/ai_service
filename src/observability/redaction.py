import re
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Final
from uuid import UUID

from pydantic import SecretBytes, SecretStr
from structlog.typing import EventDict

REDACTED: Final = "[REDACTED]"

MAX_STRING_LENGTH: Final = 256

MAX_EVENT_FIELDS: Final = 64


SENSITIVE_FIELDS: Final = frozenset(
    {
        "password",
        "secret",
        "api_key",
        "apikey",
        "token",
        "authorization",
        "cookie",
        "credentials",
        "dsn",
        "email",
        "phone",
        "query",
        "prompt",
        "content",
        "payload",
        "response_body",
        "request_body",
        "review_text",
        "access_token",
        "refresh_token",
        "user_agent",
        "ip_address",
        "exception",
        "exc_info",
        "stack",
        "stack_info",
    }
)


SAFE_STRING_FIELDS: Final = frozenset(
    {
        "event",
        "level",
        "timestamp",
        "logger",
        "service",
        "service_version",
        "environment",
        "process_role",
        "instance_id",
        "trace_id",
        "span_id",
        "correlation_id",
        "request_id",
        "tenant_id",
        "user_id",
        "run_id",
        "worker_id",
        "operation_id",
        "node",
        "branch_id",
        "status",
        "result_kind",
        "error_code",
        "error_type",
        "rpc_method",
        "grpc_status",
        "dependency",
        "model",
        "provider",
        "reason",
    }
)


SAFE_NUMERIC_FIELDS: Final = frozenset(
    {
        "attempt",
        "fence",
        "duration_ms",
        "elapsed_ms",
        "timeout_ms",
        "queue_size",
        "pending_runs",
        "active_runs",
        "batch_size",
        "count",
        "tokens_in",
        "tokens_out",
        "total_tokens",
        "cost_usd",
        "reserved_usd",
        "spent_usd",
        "retry_count",
        "dropped_logs",
    }
)


SAFE_BOOLEAN_FIELDS: Final = frozenset(
    {
        "success",
        "cache_hit",
        "retryable",
        "has_data",
        "cancelled",
        "healthy",
    }
)


SAFE_EVENT_PATTERN: Final = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.:-]{0,127}$")

SAFE_IDENTIFIER_PATTERN: Final = re.compile(r"^[a-zA-Z0-9_.:/-]{1,256}$")

EMAIL_PATTERN: Final = re.compile(
    r"\b[A-Za-z0-9._%+-]+@"
    r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)

BEARER_PATTERN: Final = re.compile(
    r"\bBearer\s+[A-Za-z0-9._~+/=-]+",
    flags=re.IGNORECASE,
)

API_KEY_PATTERN: Final = re.compile(
    r"\b(?:sk-or-v1-|sk-proj-|sk-|lsv2_pt_)"
    r"[A-Za-z0-9_-]+"
)

JWT_PATTERN: Final = re.compile(
    r"\beyJ[A-Za-z0-9_-]+\."
    r"[A-Za-z0-9_-]+\."
    r"[A-Za-z0-9_-]+\b"
)

DSN_PATTERN: Final = re.compile(
    r"\b[a-zA-Z][a-zA-Z0-9+.-]*://"
    r"[^/\s]+@"
)


def is_sensitive_field(key: str) -> bool:
    """Определяет потенциально чувствительное поле."""
    normalized_key = key.lower().replace("-", "_")

    if normalized_key in SENSITIVE_FIELDS:
        return True

    return normalized_key.endswith(
        (
            "_password",
            "_secret",
            "_api_key",
            "_token",
            "_credentials",
        )
    )


class SecretRedactor:
    """Формирует безопасные события для инфраструктуры логирования."""

    def __init__(
        self,
        known_secrets: Iterable[str] = (),
    ) -> None:
        self._known_secrets = tuple(
            sorted(
                {secret for secret in known_secrets if secret},
                key=len,
                reverse=True,
            )
        )

    def redact_text(self, value: str) -> str:
        """Маскирует известные секреты и типовые чувствительные значения."""
        result = value

        for secret in self._known_secrets:
            result = result.replace(secret, REDACTED)

        for pattern in (
            EMAIL_PATTERN,
            BEARER_PATTERN,
            API_KEY_PATTERN,
            JWT_PATTERN,
            DSN_PATTERN,
        ):
            result = pattern.sub(REDACTED, result)

        return result[:MAX_STRING_LENGTH]

    def _sanitize_string(
        self,
        key: str,
        value: str,
    ) -> str:
        """Проверяет допустимость строкового поля."""
        if isinstance(value, (SecretStr, SecretBytes)):
            return REDACTED

        if isinstance(value, Enum):
            value = value.value

        if isinstance(value, (UUID, datetime, date)):
            value = str(value)

        if not isinstance(value, str):
            return REDACTED

        if len(value) > MAX_STRING_LENGTH:
            return REDACTED

        value = self.redact_text(value)

        if key == "event":
            if not SAFE_EVENT_PATTERN.fullmatch(value):
                return "unclassified_event"

            return value

        if key == "timestamp":
            return value

        if key == "logger":
            if not SAFE_IDENTIFIER_PATTERN.fullmatch(value):
                return REDACTED

            return value

        if not SAFE_IDENTIFIER_PATTERN.fullmatch(value):
            return REDACTED

        return value

    @staticmethod
    def _sanitize_number(value: str) -> Any:
        """Проверяет допустимость числового значения."""
        if isinstance(value, bool):
            return REDACTED

        if isinstance(value, Decimal):
            if not value.is_finite():
                return REDACTED

            return str(value)

        if isinstance(value, float):
            if not (-float("inf") < value < float("inf")):
                return REDACTED

            return value

        if isinstance(value, int):
            return value

        return REDACTED

    def sanitize_event(
        self,
        event_dict: EventDict,
    ) -> EventDict:
        """Создаёт событие, содержащее только разрешённые поля."""
        result: EventDict = {}

        for index, (key, value) in enumerate(event_dict.items()):
            if index >= MAX_EVENT_FIELDS:
                break

            if not isinstance(key, str):
                continue

            if is_sensitive_field(key):
                continue

            if isinstance(value, (SecretStr, SecretBytes)):
                continue

            if value is None:
                continue

            if key in SAFE_STRING_FIELDS:
                result[key] = self._sanitize_string(
                    key,
                    value,
                )

            elif key in SAFE_NUMERIC_FIELDS:
                result[key] = self._sanitize_number(
                    value,
                )

            elif key in SAFE_BOOLEAN_FIELDS and isinstance(value, bool):
                result[key] = value

        result.setdefault(
            "event",
            "unclassified_event",
        )

        return result

    def __call__(
        self,
        logger: Any,
        method_name: str,
        event_dict: EventDict,
    ) -> EventDict:
        """Обрабатывает событие в цепочке structlog processors."""
        return self.sanitize_event(event_dict)
