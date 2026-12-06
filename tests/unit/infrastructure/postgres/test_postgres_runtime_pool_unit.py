import pytest
from sqlalchemy import URL

from src.infrastructure.postgres.runtime_pool import (
    PostgresRuntimePool,
    PostgresRuntimePoolConfig,
    PostgresRuntimePoolError,
)
from src.infrastructure.postgres.runtime_role import (
    PostgresRuntimeRole,
)


def build_pool_config(**overrides):
    """Создаёт тестовую конфигурацию runtime-пула."""
    values = {
        "url": URL.create(
            drivername="postgresql+asyncpg",
            username="ai_api",
            password="test-password",
            host="127.0.0.1",
            port=25432,
            database="ai_test",
        ),
        "role": PostgresRuntimeRole.API,
        "pool_size": 1,
        "max_overflow": 0,
    }

    values.update(overrides)

    return PostgresRuntimePoolConfig(**values)


def test_runtime_pool_configuration():
    """Проверяет корректную конфигурацию пула."""
    config = build_pool_config()

    assert config.role == PostgresRuntimeRole.API

    assert config.max_connections == 1


def test_runtime_pool_rejects_foreign_username():
    """Запрещает создание пула с неподходящей ролью."""
    with pytest.raises(
        ValueError,
        match="PostgreSQL username does not match runtime role",
    ):
        build_pool_config(
            role=PostgresRuntimeRole.EXECUTION,
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"pool_size": 0},
        {"max_overflow": -1},
        {"pool_timeout": 0},
        {"pool_recycle": 0},
    ],
)
def test_invalid_runtime_pool_configuration(overrides):
    """Отклоняет некорректные ограничения пула."""
    with pytest.raises(ValueError):
        build_pool_config(**overrides)


def test_uninitialized_pool_has_no_session_factory():
    """Запрещает получение Session Factory до запуска."""
    pool = PostgresRuntimePool(
        build_pool_config(),
    )

    assert not pool.initialized

    with pytest.raises(
        PostgresRuntimePoolError,
        match="PostgreSQL runtime pool is not initialized",
    ):
        _ = pool.session_factory


@pytest.mark.asyncio
async def test_uninitialized_pool_can_be_stopped():
    """Разрешает безопасную остановку неактивного пула."""
    pool = PostgresRuntimePool(
        build_pool_config(),
    )

    await pool.stop()

    await pool.stop()

    assert not pool.initialized


def test_claim_role_has_no_runtime_group():
    """Запрещает получение несуществующей группы Claim."""
    with pytest.raises(
        ValueError,
        match="Claim role does not have a runtime group",
    ):
        _ = PostgresRuntimeRole.CLAIM.group_name


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (
            PostgresRuntimeRole.API,
            "ai_api_runtime",
        ),
        (
            PostgresRuntimeRole.EXECUTION,
            "ai_execution_runtime",
        ),
        (
            PostgresRuntimeRole.MAINTENANCE,
            "ai_maintenance_runtime",
        ),
    ],
)
def test_inherited_runtime_group_name(
    role,
    expected,
):
    """Проверяет имена существующих runtime-групп."""
    assert role.group_name == expected
