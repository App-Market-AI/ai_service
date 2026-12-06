import pytest
from pydantic import ValidationError

from src.core.settings.postgres_runtime import (
    PostgresRuntimeSettings,
)


def test_default_runtime_settings():
    """Проверяет настройки runtime-пулов по умолчанию."""
    settings = PostgresRuntimeSettings()

    assert settings.POSTGRES_RUNTIME_ENABLED is False

    assert settings.runtime_max_connections == 35

    assert settings.POSTGRES_RUNTIME_CONNECTION_BUDGET == 40


def test_runtime_connection_budget():
    """Отклоняет превышение бюджета соединений."""
    with pytest.raises(
        ValidationError,
        match="PostgreSQL runtime connection budget exceeded",
    ):
        PostgresRuntimeSettings(
            POSTGRES_RUNTIME_CONNECTION_BUDGET=34,
        )


def test_runtime_connection_budget_exact_match():
    """Разрешает использование всего доступного бюджета."""
    settings = PostgresRuntimeSettings(
        POSTGRES_RUNTIME_CONNECTION_BUDGET=35,
    )

    assert settings.runtime_max_connections == 35


@pytest.mark.parametrize(
    "overrides",
    [
        {"POSTGRES_API_POOL_SIZE": 0},
        {"POSTGRES_EXECUTION_POOL_SIZE": 0},
        {"POSTGRES_MAINTENANCE_POOL_SIZE": 0},
        {"POSTGRES_API_MAX_OVERFLOW": -1},
        {"POSTGRES_EXECUTION_MAX_OVERFLOW": -1},
        {"POSTGRES_MAINTENANCE_MAX_OVERFLOW": -1},
        {"POSTGRES_RUNTIME_POOL_TIMEOUT_SECONDS": 0},
        {"POSTGRES_RUNTIME_POOL_RECYCLE_SECONDS": 0},
        {"POSTGRES_RUNTIME_CONNECTION_BUDGET": 0},
    ],
)
def test_invalid_runtime_pool_settings(overrides):
    """Отклоняет некорректные параметры пулов."""
    with pytest.raises(ValidationError):
        PostgresRuntimeSettings(**overrides)


@pytest.mark.parametrize(
    "field",
    [
        "POSTGRES_API_PASSWORD",
        "POSTGRES_EXECUTION_PASSWORD",
        "POSTGRES_MAINTENANCE_PASSWORD",
    ],
)
def test_empty_runtime_password(field):
    """Запрещает пустые runtime credentials."""
    with pytest.raises(
        ValidationError,
        match="PostgreSQL runtime password cannot be empty",
    ):
        PostgresRuntimeSettings(
            **{field: " "},
        )


def test_runtime_password_is_secret():
    """Не раскрывает пароль в представлении настроек."""
    settings = PostgresRuntimeSettings(
        POSTGRES_API_PASSWORD="test-secret-password",
    )

    assert "test-secret-password" not in repr(settings)

    assert "test-secret-password" not in (settings.model_dump_json())


def test_runtime_passwords_are_independent():
    """Позволяет передать credentials только одного процесса."""
    settings = PostgresRuntimeSettings(
        POSTGRES_RUNTIME_ENABLED=True,
        POSTGRES_API_PASSWORD="test-api-password",
    )

    assert settings.POSTGRES_API_PASSWORD is not None

    assert settings.POSTGRES_EXECUTION_PASSWORD is None

    assert settings.POSTGRES_MAINTENANCE_PASSWORD is None


def test_claim_disabled_preserves_connection_budget():
    """Сохраняет прежнюю ёмкость при отключённом Claim."""
    settings = PostgresRuntimeSettings()

    assert settings.runtime_max_connections == 35


def test_claim_enabled_connection_budget():
    """Учитывает дополнительный Claim Pool."""
    settings = PostgresRuntimeSettings(
        POSTGRES_RUNTIME_ENABLED=True,
        POSTGRES_CLAIM_ENABLED=True,
        POSTGRES_CLAIM_PASSWORD="test-password",
    )

    assert settings.runtime_max_connections == 40


def test_claim_requires_runtime_security():
    """Запрещает Claim без защищённых подключений."""
    with pytest.raises(ValueError):
        PostgresRuntimeSettings(
            POSTGRES_CLAIM_ENABLED=True,
            POSTGRES_CLAIM_PASSWORD="test-password",
        )


def test_claim_requires_password():
    """Запрещает запуск Claim без credentials."""
    with pytest.raises(ValueError):
        PostgresRuntimeSettings(
            POSTGRES_RUNTIME_ENABLED=True,
            POSTGRES_CLAIM_ENABLED=True,
        )


def test_claim_connection_budget_overflow():
    """Запрещает превышение бюджета подключений."""
    with pytest.raises(ValueError):
        PostgresRuntimeSettings(
            POSTGRES_RUNTIME_ENABLED=True,
            POSTGRES_CLAIM_ENABLED=True,
            POSTGRES_CLAIM_PASSWORD="test-password",
            POSTGRES_CLAIM_POOL_SIZE=10,
        )
