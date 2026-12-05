import ast
from importlib.util import resolve_name
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

SRC_ROOT = PROJECT_ROOT / "src"


def _get_module_name(file_path: Path) -> str:
    """Возвращает полное имя Python-модуля."""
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


def _get_source_paths() -> list[Path]:
    """
    Возвращает исходные Python-файлы сервиса.

    Сгенерированные protobuf-модули исключаются
    из архитектурных проверок.
    """
    paths = [
        file_path
        for file_path in SRC_ROOT.rglob("*.py")
        if "generated" not in file_path.relative_to(SRC_ROOT).parts
    ]

    assert paths, "Исходные Python-файлы не найдены"

    return paths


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


# ============================================================
# Domain Layer
# ============================================================


def test_domain_has_no_infrastructure_dependencies():
    """
    Доменный слой не зависит от инфраструктуры,
    транспорта и внешних технических библиотек.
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
            "requests",
            "aiohttp",
            "aiokafka",
            "confluent_kafka",
            "kafka",
            "langchain",
            "langchain_core",
            "langgraph",
            "langsmith",
            "openai",
            "anthropic",
            "src.infrastructure",
            "src.presentation",
            "src.application",
            "src.orchestration",
            "src.graph",
            "src.worker",
            "src.llm",
            "src.generated",
            "src.core",
            "analytics",
            "ai",
        ),
    )


# ============================================================
# Application Layer
# ============================================================


def test_application_has_no_concrete_infrastructure():
    """
    Прикладной слой использует интерфейсы,
    а не конкретные инфраструктурные адаптеры.
    """
    application_path = SRC_ROOT / "application"

    assert application_path.is_dir()

    _assert_forbidden_imports(
        paths=list(application_path.rglob("*.py")),
        forbidden_prefixes=(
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
            "google.protobuf",
            "httpx",
            "requests",
            "aiohttp",
            "aiokafka",
            "confluent_kafka",
            "kafka",
            "langchain",
            "langchain_core",
            "langgraph",
            "langsmith",
            "openai",
            "anthropic",
            "analytics",
            "ai",
        ),
    )


def test_application_ports_are_transport_independent():
    """
    Проверяет независимость Application Ports
    от транспорта и инфраструктуры.
    """
    ports_path = SRC_ROOT / "application" / "ports"

    assert ports_path.is_dir()

    _assert_forbidden_imports(
        paths=list(ports_path.rglob("*.py")),
        forbidden_prefixes=(
            "grpc",
            "google.protobuf",
            "ai",
            "analytics",
            "src.generated",
            "src.presentation",
            "src.infrastructure",
            "sqlalchemy",
            "asyncpg",
            "psycopg",
            "redis",
            "httpx",
            "aiokafka",
            "confluent_kafka",
            "kafka",
            "langgraph",
            "langchain",
            "langchain_core",
            "openai",
        ),
    )


def test_application_schemas_are_transport_independent():
    """
    Проверяет независимость Application DTO
    от транспорта, ORM и инфраструктуры.
    """
    schemas_path = SRC_ROOT / "application" / "schemas"

    assert schemas_path.is_dir()

    _assert_forbidden_imports(
        paths=list(schemas_path.rglob("*.py")),
        forbidden_prefixes=(
            "grpc",
            "google.protobuf",
            "ai",
            "analytics",
            "sqlalchemy",
            "asyncpg",
            "psycopg",
            "redis",
            "httpx",
            "aiokafka",
            "confluent_kafka",
            "kafka",
            "langgraph",
            "langchain",
            "langchain_core",
            "src.generated",
            "src.infrastructure",
            "src.presentation",
        ),
    )


# ============================================================
# Presentation Layer
# ============================================================


def test_presentation_does_not_execute_research():
    """
    Presentation Layer не запускает граф,
    Worker или LLM Provider напрямую.
    """
    presentation_path = SRC_ROOT / "presentation"

    assert presentation_path.is_dir()

    _assert_forbidden_imports(
        paths=list(presentation_path.rglob("*.py")),
        forbidden_prefixes=(
            "langgraph",
            "langchain",
            "langchain_core",
            "langchain_openai",
            "langsmith",
            "openai",
            "anthropic",
            "src.graph",
            "src.orchestration",
            "src.worker",
            "src.llm",
            "src.infrastructure.llm",
            "src.infrastructure.analytics",
            "src.infrastructure.kafka",
            "analytics",
        ),
    )


def test_grpc_servicers_do_not_import_external_clients():
    """
    Запрещает прямое обращение gRPC Servicers
    к внешним клиентам и инфраструктуре.
    """
    servicers_path = SRC_ROOT / "presentation" / "grpc" / "servicers"

    assert servicers_path.is_dir()

    _assert_forbidden_imports(
        paths=list(servicers_path.rglob("*.py")),
        forbidden_prefixes=(
            "sqlalchemy",
            "asyncpg",
            "psycopg",
            "redis",
            "httpx",
            "requests",
            "aiohttp",
            "aiokafka",
            "confluent_kafka",
            "kafka",
            "openai",
            "anthropic",
            "langchain",
            "langchain_core",
            "langgraph",
            "langsmith",
            "src.infrastructure",
            "src.orchestration",
            "src.graph",
            "src.worker",
            "src.llm",
            "analytics",
            "qdrant_client",
            "clickhouse_connect",
            "clickhouse_driver",
        ),
    )


# ============================================================
# Analytics Storage Boundaries
# ============================================================


def test_ai_service_has_no_direct_analytics_storage():
    """
    AI Service не использует прямые подключения
    к ClickHouse и Qdrant.
    """
    _assert_forbidden_imports(
        paths=_get_source_paths(),
        forbidden_prefixes=(
            "clickhouse_connect",
            "clickhouse_driver",
            "asynch",
            "aiochclient",
            "qdrant_client",
        ),
    )


# ============================================================
# Control Plane Architecture v3.0
# ============================================================


def test_control_plane_has_no_ai_execution_dependencies():
    """
    Запрещает зависимости исполнительного микросервиса
    во всех исходных модулях AI Service.

    LangGraph, Analytics Tools и LLM Gateway должны
    находиться в отдельном ai_worker_service.
    """
    _assert_forbidden_imports(
        paths=_get_source_paths(),
        forbidden_prefixes=(
            "langgraph",
            "langchain",
            "langchain_core",
            "langchain_openai",
            "langchain_community",
            "langsmith",
            "openai",
            "anthropic",
            "litellm",
            "src.infrastructure.llm",
            "src.infrastructure.analytics",
            "src.orchestration.langgraph",
            "src.worker",
            "src.graph",
            "src.llm",
            "src.main_worker",
            "src.generated.analytics",
            "analytics",
        ),
    )


def test_legacy_execution_modules_have_no_runtime():
    """
    Запрещает развитие устаревших модулей исполнения.

    До удаления legacy-каталогов допускаются только
    пустые Python-файлы и документация модулей.
    """
    legacy_paths = (
        SRC_ROOT / "graph",
        SRC_ROOT / "llm",
        SRC_ROOT / "worker",
        SRC_ROOT / "orchestration" / "langgraph",
        SRC_ROOT / "main_worker.py",
    )

    violations: list[str] = []

    for path in legacy_paths:
        if not path.exists():
            continue

        files = [path] if path.is_file() else list(path.rglob("*.py"))

        for file_path in sorted(files):
            tree = ast.parse(
                file_path.read_text(
                    encoding="utf-8",
                ),
                filename=str(file_path),
            )

            for node in tree.body:
                # Разрешаем только строковую документацию.
                if (
                    isinstance(node, ast.Expr)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    continue

                relative_path = file_path.relative_to(
                    PROJECT_ROOT,
                )

                violations.append(
                    f"{relative_path}:{node.lineno}: {type(node).__name__}"
                )

    assert not violations, (
        "Исполнительная логика должна находиться "
        "в ai_worker_service:\n" + "\n".join(violations)
    )


def test_start_research_does_not_execute_external_io():
    """
    Запрещает прямые зависимости от внешних клиентов
    в сценарии принятия нового исследования.

    StartResearch должен работать с PostgreSQL
    через Application Ports и Unit of Work.

    Публикация Kafka-сообщений должна выполняться
    через Transactional Outbox после COMMIT.
    """
    path = SRC_ROOT / "application" / "use_cases" / "start_research.py"

    assert path.is_file()

    _assert_forbidden_imports(
        paths=[path],
        forbidden_prefixes=(
            "aiokafka",
            "confluent_kafka",
            "kafka",
            "httpx",
            "requests",
            "aiohttp",
            "grpc",
            "redis",
            "sqlalchemy",
            "asyncpg",
            "langgraph",
            "langchain",
            "langchain_core",
            "langsmith",
            "openai",
            "anthropic",
            "src.infrastructure",
            "src.presentation",
            "src.worker",
            "src.graph",
            "src.llm",
            "src.orchestration",
            "analytics",
        ),
    )


# ============================================================
# Import Parser Tests
# ============================================================


def test_import_parser_detects_relative_imports(
    tmp_path: Path,
    monkeypatch,
):
    """Проверяет обнаружение относительных импортов."""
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
    """Проверяет импорт модуля через from import."""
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


def test_control_plane_has_no_legacy_capacity_orm():
    """Запрещает использование удалённой global capacity ORM."""
    _assert_forbidden_imports(
        paths=_get_source_paths(),
        forbidden_prefixes=(
            "src.infrastructure.postgres.models.ai_global_capacity",
            "src.infrastructure.postgres.models.AiGlobalCapacity",
            "src.infrastructure.postgres.AiGlobalCapacity",
        ),
    )

    legacy_model = (
        SRC_ROOT / "infrastructure" / "postgres" / "models" / "ai_global_capacity.py"
    )

    assert not legacy_model.exists()
