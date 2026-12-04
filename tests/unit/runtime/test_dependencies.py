import sys
from importlib import import_module
from importlib.metadata import version
from typing import Final

import pytest

RUNTIME_PACKAGES: Final = (
    ("pydantic", "pydantic"),
    ("pydantic-settings", "pydantic_settings"),
    ("protobuf", "google.protobuf"),
    ("grpcio", "grpc"),
    ("grpcio-health-checking", "grpc_health.v1.health"),
    ("grpcio-reflection", "grpc_reflection.v1alpha.reflection"),
    ("asyncpg", "asyncpg"),
    ("alembic", "alembic"),
    ("sqlalchemy", "sqlalchemy"),
    ("redis", "redis.asyncio"),
    ("langgraph", "langgraph.graph"),
    ("langchain-core", "langchain_core"),
    ("httpx", "httpx"),
    ("structlog", "structlog"),
)


DEVELOPMENT_PACKAGES: Final = (
    ("pytest", "pytest"),
    ("pytest-asyncio", "pytest_asyncio"),
    ("pytest-cov", "pytest_cov"),
    ("ruff", "ruff"),
    ("mypy", "mypy"),
    ("import-linter", "importlinter"),
    ("pip-audit", "pip_audit"),
    ("grpcio-tools", "grpc_tools"),
    # Type Stubs проверяются только через metadata.
    ("types-grpcio", None),
    ("types-grpcio-health-checking", None),
    ("types-grpcio-reflection", None),
)


def test_python_runtime() -> None:
    """Проверяет соответствие Python согласованной версии."""
    assert sys.version_info[:2] == (3, 14), "AI Service должен использовать Python 3.14"


@pytest.mark.parametrize(
    ("distribution_name", "module_name"),
    RUNTIME_PACKAGES,
)
def test_runtime_dependency(
    distribution_name: str,
    module_name: str,
) -> None:
    """Проверяет установку и импорт production-зависимости."""
    installed_version = version(distribution_name)
    module = import_module(module_name)

    assert installed_version
    assert module is not None


@pytest.mark.parametrize(
    ("distribution_name", "module_name"),
    DEVELOPMENT_PACKAGES,
)
def test_development_dependency(
    distribution_name: str,
    module_name: str | None,
) -> None:
    """Проверяет установку и импорт development-зависимости."""
    installed_version = version(distribution_name)

    assert installed_version

    if module_name is not None:
        module = import_module(module_name)

        assert module is not None


def test_grpc_asyncio_available() -> None:
    """Проверяет наличие асинхронного gRPC API."""
    grpc = import_module("grpc")

    assert hasattr(grpc, "aio")
    assert callable(grpc.aio.server)
    assert callable(grpc.aio.insecure_channel)


def test_sqlalchemy_asyncio_available() -> None:
    """Проверяет наличие асинхронного SQLAlchemy API."""
    sqlalchemy_asyncio = import_module("sqlalchemy.ext.asyncio")

    assert callable(sqlalchemy_asyncio.create_async_engine)

    assert callable(sqlalchemy_asyncio.async_sessionmaker)


def test_langgraph_available() -> None:
    """Проверяет доступность основных компонентов LangGraph."""
    langgraph = import_module("langgraph.graph")

    assert hasattr(langgraph, "StateGraph")
    assert hasattr(langgraph, "START")
    assert hasattr(langgraph, "END")


def test_redis_asyncio_available() -> None:
    """Проверяет наличие асинхронного Redis Client."""
    redis_asyncio = import_module("redis.asyncio")

    assert hasattr(redis_asyncio, "Redis")


def test_httpx_async_client_available() -> None:
    """Проверяет наличие асинхронного HTTP Client."""
    httpx = import_module("httpx")

    assert hasattr(httpx, "AsyncClient")
