import pytest
from pydantic import ValidationError

from src.core.settings.postgres_runtime import (
    PostgresRuntimeSettings,
)


def test_finalization_disabled_by_default():
    """Не включает финализацию по умолчанию."""
    settings = PostgresRuntimeSettings()

    assert not settings.POSTGRES_FINALIZATION_ENABLED

    assert settings.POSTGRES_FINALIZATION_PASSWORD is None


def test_finalization_requires_runtime_security():
    """Запрещает финализацию без runtime-безопасности."""
    with pytest.raises(
        ValidationError,
        match="Finalization requires PostgreSQL runtime security",
    ):
        PostgresRuntimeSettings(
            POSTGRES_FINALIZATION_ENABLED=True,
            POSTGRES_FINALIZATION_PASSWORD="test-password",
        )


def test_finalization_requires_password():
    """Требует отдельные PostgreSQL credentials."""
    with pytest.raises(
        ValidationError,
        match="Finalization database password is required",
    ):
        PostgresRuntimeSettings(
            POSTGRES_RUNTIME_ENABLED=True,
            POSTGRES_FINALIZATION_ENABLED=True,
        )


def test_finalization_rejects_empty_password():
    """Запрещает пустой пароль роли финализации."""
    with pytest.raises(
        ValidationError,
        match="PostgreSQL runtime password cannot be empty",
    ):
        PostgresRuntimeSettings(
            POSTGRES_RUNTIME_ENABLED=True,
            POSTGRES_FINALIZATION_ENABLED=True,
            POSTGRES_FINALIZATION_PASSWORD=" ",
        )


def test_finalization_counts_connection_budget():
    """Учитывает пул финализации в общем бюджете соединений."""
    settings = PostgresRuntimeSettings(
        POSTGRES_RUNTIME_ENABLED=True,
        POSTGRES_FINALIZATION_ENABLED=True,
        POSTGRES_FINALIZATION_PASSWORD="test-password",
        POSTGRES_FINALIZATION_POOL_SIZE=3,
        POSTGRES_FINALIZATION_MAX_OVERFLOW=2,
        POSTGRES_RUNTIME_CONNECTION_BUDGET=40,
    )

    assert settings.runtime_max_connections == 40


def test_finalization_and_claim_share_connection_budget():
    """Учитывает одновременно Claim и Finalization Pool."""
    settings = PostgresRuntimeSettings(
        POSTGRES_RUNTIME_ENABLED=True,
        POSTGRES_CLAIM_ENABLED=True,
        POSTGRES_CLAIM_PASSWORD="claim-password",
        POSTGRES_FINALIZATION_ENABLED=True,
        POSTGRES_FINALIZATION_PASSWORD="finalization-password",
        POSTGRES_RUNTIME_CONNECTION_BUDGET=45,
    )

    assert settings.runtime_max_connections == 45


def test_finalization_rejects_exceeded_connection_budget():
    """Запрещает превышение общего Connection Budget."""
    with pytest.raises(
        ValidationError,
        match="PostgreSQL runtime connection budget exceeded",
    ):
        PostgresRuntimeSettings(
            POSTGRES_RUNTIME_ENABLED=True,
            POSTGRES_CLAIM_ENABLED=True,
            POSTGRES_CLAIM_PASSWORD="claim-password",
            POSTGRES_FINALIZATION_ENABLED=True,
            POSTGRES_FINALIZATION_PASSWORD="finalization-password",
            POSTGRES_RUNTIME_CONNECTION_BUDGET=40,
        )


def test_disabled_finalization_does_not_consume_budget():
    """Не учитывает отключённый пул финализации."""
    settings = PostgresRuntimeSettings(
        POSTGRES_FINALIZATION_ENABLED=False,
        POSTGRES_FINALIZATION_POOL_SIZE=20,
        POSTGRES_FINALIZATION_MAX_OVERFLOW=20,
    )

    assert settings.runtime_max_connections == 35


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1,
        21,
    ],
)
def test_rejects_invalid_finalization_pool_size(value):
    """Проверяет допустимые границы размера пула."""
    with pytest.raises(ValidationError):
        PostgresRuntimeSettings(
            POSTGRES_FINALIZATION_POOL_SIZE=value,
        )


@pytest.mark.parametrize(
    "value",
    [
        -1,
        21,
    ],
)
def test_rejects_invalid_finalization_overflow(value):
    """Проверяет допустимые границы Pool Overflow."""
    with pytest.raises(ValidationError):
        PostgresRuntimeSettings(
            POSTGRES_FINALIZATION_MAX_OVERFLOW=value,
        )


@pytest.mark.parametrize(
    "value",
    [
        0,
        3599,
        604801,
    ],
)
def test_rejects_invalid_receipt_retention(value):
    """Проверяет срок хранения идемпотентных команд."""
    with pytest.raises(ValidationError):
        PostgresRuntimeSettings(
            POSTGRES_FINALIZATION_RECEIPT_RETENTION_SECONDS=value,
        )


@pytest.mark.parametrize(
    "value",
    [
        0,
        366,
    ],
)
def test_rejects_invalid_result_retention(value):
    """Проверяет срок хранения терминальных результатов."""
    with pytest.raises(ValidationError):
        PostgresRuntimeSettings(
            POSTGRES_FINALIZATION_RESULT_RETENTION_DAYS=value,
        )
