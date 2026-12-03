import argparse
import sys
from importlib import import_module
from importlib.metadata import (
    PackageNotFoundError,
    version,
)
from typing import Final

RUNTIME_PACKAGES: Final = (
    ("pydantic", "pydantic"),
    ("pydantic-settings", "pydantic_settings"),
    ("protobuf", "google.protobuf"),
    ("grpcio", "grpc"),
    ("grpcio-health-checking", "grpc_health.v1.health"),
    ("grpcio-reflection", "grpc_reflection.v1alpha.reflection"),
    ("asyncpg", "asyncpg"),
    ("alembic", "alembic"),
    ("sqlalchemy", "sqlalchemy.ext.asyncio"),
    ("redis", "redis.asyncio"),
    ("langgraph", "langgraph.graph"),
    ("langchain-core", "langchain_core"),
    ("httpx", "httpx"),
    ("structlog", "structlog"),
)


DEV_PACKAGES: Final = (
    ("pytest", "pytest"),
    ("pytest-asyncio", "pytest_asyncio"),
    ("pytest-cov", "pytest_cov"),
    ("ruff", "ruff"),
    ("mypy", "mypy"),
    ("import-linter", "importlinter"),
    ("pip-audit", "pip_audit"),
    ("grpcio-tools", "grpc_tools"),
)


def check_package(
    distribution_name: str,
    module_name: str,
) -> bool:
    """Проверяет установку и возможность импорта зависимости."""
    try:
        installed_version = version(distribution_name)

        import_module(module_name)

    except (PackageNotFoundError, ImportError, OSError) as exc:
        print(f"[FAILED] {distribution_name}: {type(exc).__name__}")

        return False

    print(f"[OK] {distribution_name}: {installed_version}")

    return True


def main() -> int:
    """Выполняет диагностику Python Runtime."""
    parser = argparse.ArgumentParser(
        description="AI Service Runtime Audit",
    )

    parser.add_argument(
        "--with-dev",
        action="store_true",
        help="Проверять development-зависимости",
    )

    args = parser.parse_args()

    print("AI Service Runtime Audit")
    print("=" * 60)

    print(f"Python: {sys.version.split()[0]}")
    print(f"Executable: {sys.executable}")

    if sys.version_info[:2] != (3, 14):
        print("[FAILED] Expected Python 3.14")
        return 1

    packages = list(RUNTIME_PACKAGES)

    if args.with_dev:
        packages.extend(DEV_PACKAGES)

    failed_packages: list[str] = []

    for distribution_name, module_name in packages:
        if not check_package(
            distribution_name,
            module_name,
        ):
            failed_packages.append(distribution_name)

    print("=" * 60)

    if failed_packages:
        print("Runtime audit failed: " + ", ".join(failed_packages))

        return 1

    print(f"Runtime audit passed: {len(packages)} packages")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
