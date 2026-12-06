import argparse
import sys
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version

PackageSpec = tuple[str, str | None]


PRODUCTION_PACKAGES: tuple[PackageSpec, ...] = (
    ("pydantic", "pydantic"),
    ("pydantic-settings", "pydantic_settings"),
    ("protobuf", "google.protobuf"),
    ("grpcio", "grpc"),
    ("grpcio-health-checking", "grpc_health"),
    ("grpcio-reflection", "grpc_reflection"),
    ("asyncpg", "asyncpg"),
    ("alembic", "alembic"),
    ("sqlalchemy", "sqlalchemy"),
    ("redis", "redis"),
    ("langgraph", "langgraph"),
    ("langchain-core", "langchain_core"),
    ("httpx", "httpx"),
    ("structlog", "structlog"),
    ("PyJWT", "jwt"),
    ("cryptography", "cryptography"),
)


DEV_PACKAGES: tuple[PackageSpec, ...] = (
    ("pytest", "pytest"),
    ("pytest-asyncio", "pytest_asyncio"),
    ("pytest-cov", "pytest_cov"),
    ("ruff", "ruff"),
    ("mypy", "mypy"),
    ("import-linter", "importlinter"),
    ("pip-audit", "pip_audit"),
    ("grpcio-tools", "grpc_tools"),
    # Type Stubs не содержат обычных runtime-модулей.
    ("types-grpcio", None),
    ("types-grpcio-health-checking", None),
    ("types-grpcio-reflection", None),
)


def check_python_version() -> bool:
    """Проверяет поддерживаемую версию Python."""
    return sys.version_info[:2] == (3, 14)


def check_package(
    distribution_name: str,
    module_name: str | None,
) -> bool:
    """Проверяет наличие distribution и доступность Python-модуля."""
    try:
        package_version = version(distribution_name)

        # Для Type Stubs достаточно проверки distribution.
        if module_name is not None:
            import_module(module_name)

    except PackageNotFoundError:
        print(f"[FAIL] {distribution_name}: package is not installed")

        return False

    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] {distribution_name}: {type(exc).__name__}")

        return False

    print(f"[OK] {distribution_name}: {package_version}")

    return True


def main() -> int:
    """Запускает аудит Python Runtime и зависимостей."""
    parser = argparse.ArgumentParser(
        description="AI Service Runtime Audit",
    )

    parser.add_argument(
        "--with-dev",
        action="store_true",
        help="Check development dependencies",
    )

    args = parser.parse_args()

    print("AI Service Runtime Audit")
    print("=" * 60)

    print(
        f"Python: "
        f"{sys.version_info.major}."
        f"{sys.version_info.minor}."
        f"{sys.version_info.micro}"
    )

    print(f"Executable: {sys.executable}")

    if not check_python_version():
        print("[FAIL] Python 3.14 is required")

        return 1

    packages = PRODUCTION_PACKAGES

    if args.with_dev:
        packages += DEV_PACKAGES

    failed_packages: list[str] = []

    for distribution_name, module_name in packages:
        if not check_package(
            distribution_name,
            module_name,
        ):
            failed_packages.append(distribution_name)

    print("=" * 60)

    if failed_packages:
        print(f"Runtime audit failed: {len(failed_packages)} packages")

        for package_name in failed_packages:
            print(f" - {package_name}")

        return 1

    print(f"Runtime audit passed: {len(packages)} packages")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
