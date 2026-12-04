import ast
from importlib.util import resolve_name
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

SRC_ROOT = PROJECT_ROOT / "src"


def _get_module_name(file_path: Path) -> str:
    """
    Возвращает полное имя Python-модуля.
    """
    relative_path = file_path.relative_to(
        PROJECT_ROOT,
    ).with_suffix("")

    return ".".join(relative_path.parts)


def _get_imports(file_path: Path) -> set[str]:
    """
    Получает абсолютные и относительные импорты
    из Python-файла без выполнения его кода.
    """
    source = file_path.read_text(
        encoding="utf-8",
    )

    tree = ast.parse(
        source,
        filename=str(file_path),
    )

    module_name = _get_module_name(file_path)

    package_name = module_name.rpartition(".")[0]

    imports: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)

        elif isinstance(node, ast.ImportFrom):
            imported_module = node.module or ""

            if node.level:
                imported_module = resolve_name(
                    "." * node.level + imported_module,
                    package_name,
                )

            if imported_module:
                imports.add(imported_module)

            for alias in node.names:
                if alias.name != "*":
                    imports.add(f"{imported_module}.{alias.name}")

    return imports


def _matches_prefix(
    module: str,
    prefix: str,
) -> bool:
    """
    Проверяет принадлежность импорта
    к запрещённому пакету.
    """
    return module == prefix or module.startswith(f"{prefix}.")


def _assert_forbidden_imports(
    *,
    paths: list[Path],
    forbidden_prefixes: tuple[str, ...],
) -> None:
    """
    Проверяет отсутствие запрещённых зависимостей.

    Выводит все обнаруженные нарушения архитектуры.
    """
    violations: list[str] = []

    for file_path in sorted(set(paths)):
        imports = _get_imports(file_path)

        for imported_module in sorted(imports):
            if any(
                _matches_prefix(
                    imported_module,
                    prefix,
                )
                for prefix in forbidden_prefixes
            ):
                relative_path = file_path.relative_to(
                    PROJECT_ROOT,
                )

                violations.append(f"{relative_path}: {imported_module}")

    assert not violations, "Обнаружены нарушения архитектуры:\n" + "\n".join(violations)


def test_domain_has_no_infrastructure_dependencies():
    """
    Доменный слой не зависит от инфраструктуры
    и внешних технических библиотек.
    """
    domain_path = SRC_ROOT / "domain"

    assert domain_path.is_dir()

    _assert_forbidden_imports(
        paths=list(domain_path.rglob("*.py")),
        forbidden_prefixes=(
            "sqlalchemy",
            "asyncpg",
            "psycopg",
            "redis",
            "grpc",
            "google.protobuf",
            "httpx",
            "langchain",
            "langchain_core",
            "langgraph",
            "openai",
            "src.infrastructure",
            "src.infrastructure",
            "src.presentation",
            "src.application",
            "src.orchestration",
            "src.graph",
            "src.worker",
            "src.llm",
            "src.generated",
            "src.core",
            "analytics.v1",
            "ai.v1",
        ),
    )


def test_application_has_no_concrete_infrastructure():
    """
    Прикладной слой использует интерфейсы,
    а не конкретные инфраструктурные адаптеры.
    """
    application_path = SRC_ROOT / "application"

    # Application Layer будет создан
    # на последующих этапах разработки.
    if not application_path.is_dir():
        import pytest

        pytest.skip("Application Layer ещё не реализован")

    _assert_forbidden_imports(
        paths=list(application_path.rglob("*.py")),
        forbidden_prefixes=(
            "src.infrastructure",
            "src.infrastructure",
            "src.presentation",
            "src.orchestration",
            "src.graph",
            "src.worker",
            "src.llm",
            "src.generated",
            "sqlalchemy",
            "asyncpg",
            "psycopg",
            "redis",
            "grpc",
            "httpx",
            "openai",
            "analytics.v1",
            "ai.v1",
        ),
    )


def test_presentation_does_not_execute_research():
    """
    Presentation Layer не запускает граф,
    Worker или LLM Provider напрямую.
    """
    presentation_path = SRC_ROOT / "presentation"

    assert presentation_path.is_dir()

    _assert_forbidden_imports(
        paths=list(
            presentation_path.rglob("*.py"),
        ),
        forbidden_prefixes=(
            "langgraph",
            "langchain",
            "langchain_core",
            "openai",
            "src.graph",
            "src.orchestration",
            "src.worker",
            "src.llm",
            "src.infrastructure.llm",
            "src.infrastructure.llm",
            "src.infrastructure.analytics",
            "src.infrastructure.analytics",
        ),
    )


def test_ai_service_has_no_direct_analytics_storage():
    """
    AI Service не использует прямые подключения
    к ClickHouse и Qdrant.
    """
    paths = [
        file_path
        for file_path in SRC_ROOT.rglob("*.py")
        if "generated"
        not in file_path.relative_to(
            SRC_ROOT,
        ).parts
    ]

    assert paths

    _assert_forbidden_imports(
        paths=paths,
        forbidden_prefixes=(
            "clickhouse_connect",
            "clickhouse_driver",
            "asynch",
            "aiochclient",
            "qdrant_client",
        ),
    )


def test_import_parser_detects_relative_imports(
    tmp_path: Path,
    monkeypatch,
):
    """
    Проверяет обнаружение относительных импортов.
    """
    monkeypatch.setitem(
        globals(),
        "PROJECT_ROOT",
        tmp_path,
    )

    module_path = tmp_path / "src" / "domain" / "research.py"

    module_path.parent.mkdir(
        parents=True,
    )

    module_path.write_text(
        "from ..infrastructure import postgres\nimport sqlalchemy\n",
        encoding="utf-8",
    )

    imports = _get_imports(module_path)

    assert "src.infrastructure" in imports

    assert "src.infrastructure.postgres" in imports

    assert "sqlalchemy" in imports


def test_import_parser_detects_package_members(
    tmp_path: Path,
    monkeypatch,
):
    """
    Проверяет импорт модуля через from import.
    """
    monkeypatch.setitem(
        globals(),
        "PROJECT_ROOT",
        tmp_path,
    )

    module_path = tmp_path / "src" / "domain" / "research.py"

    module_path.parent.mkdir(
        parents=True,
    )

    module_path.write_text(
        "from src import infrastructure\n",
        encoding="utf-8",
    )

    imports = _get_imports(module_path)

    assert "src.infrastructure" in imports


def test_import_prefix_matching():
    """
    Проверяет корректность определения
    принадлежности импорта пакету.
    """
    assert _matches_prefix(
        "sqlalchemy",
        "sqlalchemy",
    )

    assert _matches_prefix(
        "sqlalchemy.ext.asyncio",
        "sqlalchemy",
    )

    assert not _matches_prefix(
        "sqlalchemy_custom",
        "sqlalchemy",
    )


def test_application_ports_are_transport_independent():
    """Проверяет независимость Application Ports от транспорта."""
    import ast
    from pathlib import Path

    ports_dir = Path("src/application/ports")

    forbidden_prefixes = (
        "grpc",
        "ai.v1",
        "src.presentation",
        "src.infrastructure",
        "sqlalchemy",
        "asyncpg",
        "redis",
        "langgraph",
        "langchain",
    )

    violations = []

    for path in ports_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            modules = []

            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)

            elif isinstance(node, ast.ImportFrom):  # noqa: SIM102
                if node.module is not None:
                    modules.append(node.module)

            for module in modules:
                if any(
                    module == prefix or module.startswith(prefix + ".")
                    for prefix in forbidden_prefixes
                ):
                    violations.append(f"{path}: {module}")

    assert not violations, violations


def test_grpc_servicers_do_not_import_external_clients():
    """Запрещает прямое обращение API к внешним зависимостям."""
    import ast
    from pathlib import Path

    root = Path("src/presentation/grpc/servicers")

    forbidden_prefixes = (
        "sqlalchemy",
        "asyncpg",
        "psycopg",
        "redis",
        "httpx",
        "openai",
        "langchain",
        "langchain_core",
        "langgraph",
        "src.infrastructure",
        "src.orchestration",
        "src.graph",
        "analytics",
        "qdrant_client",
        "clickhouse_connect",
    )

    violations = []

    assert root.is_dir()

    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            modules = []

            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)

            elif isinstance(node, ast.ImportFrom):  # noqa: SIM102
                if node.module is not None:
                    modules.append(node.module)

            for module in modules:
                if any(
                    module == prefix or module.startswith(prefix + ".")
                    for prefix in forbidden_prefixes
                ):
                    violations.append(f"{path}:{node.lineno}: {module}")

    assert not violations, violations


def test_application_schemas_are_transport_independent():
    """Проверяет независимость Application DTO от транспорта и ORM."""
    import ast
    from pathlib import Path

    root = Path("src/application/schemas")

    forbidden_prefixes = (
        "grpc",
        "google.protobuf",
        "ai.v1",
        "analytics.v1",
        "sqlalchemy",
        "asyncpg",
        "redis",
        "langgraph",
        "src.infrastructure",
        "src.presentation",
    )

    violations = []

    assert root.is_dir()

    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            modules = []

            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)

            elif isinstance(node, ast.ImportFrom):  # noqa: SIM102
                if node.module is not None:
                    modules.append(node.module)

            for module in modules:
                if any(
                    module == prefix or module.startswith(prefix + ".")
                    for prefix in forbidden_prefixes
                ):
                    violations.append(f"{path}:{node.lineno}: {module}")

    assert not violations, violations
