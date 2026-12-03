from decimal import Decimal

import pytest
from pydantic import SecretStr

from src.observability.redaction import (
    REDACTED,
    SecretRedactor,
    is_sensitive_field,
)


@pytest.fixture
def redactor() -> SecretRedactor:
    """Создаёт обработчик чувствительных данных."""
    return SecretRedactor(
        known_secrets=(
            "postgres-test-password",
            "redis-test-password",
            "openrouter-test-key",
        ),
    )


def test_safe_event_is_preserved(
    redactor: SecretRedactor,
) -> None:
    """Проверяет сохранение безопасного события."""
    result = redactor.sanitize_event(
        {
            "event": "research_started",
            "run_id": "run-1",
            "tenant_id": "125",
            "attempt": 1,
            "fence": 2,
        }
    )

    assert result == {
        "event": "research_started",
        "run_id": "run-1",
        "tenant_id": "125",
        "attempt": 1,
        "fence": 2,
    }


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "POSTGRES_PASSWORD",
        "REDIS_PASSWORD",
        "OPENROUTER_API_KEY",
        "LANGSMITH_API_KEY",
        "authorization",
        "access_token",
        "refresh_token",
        "cookie",
        "credentials",
        "email",
        "phone",
        "query",
        "prompt",
        "payload",
        "response_body",
        "review_text",
    ],
)
def test_sensitive_field_detection(
    key: str,
) -> None:
    """Проверяет обнаружение чувствительных полей."""
    assert is_sensitive_field(key)


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "api_key",
        "authorization",
        "query",
        "prompt",
        "email",
        "response_body",
        "payload",
    ],
)
def test_sensitive_fields_are_removed(
    redactor: SecretRedactor,
    key: str,
) -> None:
    """Проверяет удаление чувствительных данных."""
    result = redactor.sanitize_event(
        {
            "event": "provider_request",
            key: "private-value",
        }
    )

    assert key not in result

    assert "private-value" not in str(result)


def test_unknown_fields_are_removed(
    redactor: SecretRedactor,
) -> None:
    """Проверяет фильтрацию произвольных объектов."""
    result = redactor.sanitize_event(
        {
            "event": "research_started",
            "unknown": {
                "secret": "private-data",
            },
        }
    )

    assert "unknown" not in result


def test_known_secret_is_redacted(
    redactor: SecretRedactor,
) -> None:
    """Проверяет маскирование известного секрета."""
    result = redactor.redact_text(
        "Value: openrouter-test-key",
    )

    assert result == f"Value: {REDACTED}"


@pytest.mark.parametrize(
    "value",
    [
        "customer@example.com",
        "Bearer secret-token",
        "sk-or-v1-test-key",
        "sk-proj-example",
        "eyJabc.def.ghi",
        "postgresql://user:password@localhost/db",
    ],
)
def test_sensitive_text_patterns(
    redactor: SecretRedactor,
    value: str,
) -> None:
    """Проверяет маскирование типовых чувствительных значений."""
    result = redactor.redact_text(value)

    assert REDACTED in result

    assert value not in result


def test_secretstr_is_not_logged(
    redactor: SecretRedactor,
) -> None:
    """Проверяет обработку SecretStr."""
    result = redactor.sanitize_event(
        {
            "event": "provider_request",
            "model": SecretStr("private-secret"),
        }
    )

    assert "private-secret" not in str(result)

    assert "model" not in result


def test_free_form_event_is_rejected(
    redactor: SecretRedactor,
) -> None:
    """Проверяет исключение произвольного текста события."""
    result = redactor.sanitize_event(
        {
            "event": ("User submitted a private question"),
        }
    )

    assert result["event"] == "unclassified_event"


def test_decimal_cost_is_preserved(
    redactor: SecretRedactor,
) -> None:
    """Проверяет точное представление денежной суммы."""
    result = redactor.sanitize_event(
        {
            "event": "llm_settled",
            "cost_usd": Decimal("0.000124"),
        }
    )

    assert result["cost_usd"] == "0.000124"


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_non_finite_numbers_are_redacted(
    redactor: SecretRedactor,
    value,
) -> None:
    """Проверяет обработку невалидных числовых значений."""
    result = redactor.sanitize_event(
        {
            "event": "llm_settled",
            "cost_usd": value,
        }
    )

    assert result["cost_usd"] == REDACTED


def test_oversized_string_is_rejected(
    redactor: SecretRedactor,
) -> None:
    """Проверяет ограничение размера строковых полей."""
    result = redactor.sanitize_event(
        {
            "event": "research_started",
            "run_id": "a" * 10_000,
        }
    )

    assert result["run_id"] == REDACTED


def test_exception_payload_is_removed(
    redactor: SecretRedactor,
) -> None:
    """Проверяет исключение сырых данных исключения."""
    result = redactor.sanitize_event(
        {
            "event": "provider_failed",
            "error_type": "RuntimeError",
            "exception": "secret-exception-data",
            "exc_info": RuntimeError("secret-exception-data"),
        }
    )

    assert result["error_type"] == "RuntimeError"

    assert "exception" not in result

    assert "exc_info" not in result

    assert "secret-exception-data" not in str(
        result,
    )
