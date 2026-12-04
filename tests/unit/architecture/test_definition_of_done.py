import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

PROJECT_ROOT: Final = Path(__file__).resolve().parents[3]

ARCHITECTURE_ROOT: Final = PROJECT_ROOT / "docs" / "architecture"

DEFINITION_OF_DONE_PATH: Final = ARCHITECTURE_ROOT / "definition-of-done.md"

ACCEPTANCE_MATRIX_PATH: Final = ARCHITECTURE_ROOT / "acceptance-matrix.md"


EXPECTED_REQUIREMENT_IDS: Final = frozenset(
    f"REQ-{number:03d}" for number in range(1, 101)
)


TASK_COUNTS: Final = {
    "A": 6,
    "B": 6,
    "C": 6,
    "D": 7,
    "E": 7,
    "F": 7,
    "G": 7,
    "H": 9,
    "I": 9,
    "J": 7,
    "K": 5,
    "L": 7,
    "M": 6,
}


VALID_TASK_IDS: Final = frozenset(
    f"{stage}-{number:02d}"
    for stage, count in TASK_COUNTS.items()
    for number in range(1, count + 1)
)


ALLOWED_STATUSES: Final = frozenset(
    {
        "PLANNED",
        "IMPLEMENTED",
        "PASSED",
        "FAILED",
        "BLOCKED",
    }
)


REQUIRED_SECTIONS: Final = (
    "Readiness Levels",
    "General Task Requirements",
    "Code Quality",
    "Architecture Requirements",
    "Async and Resource Management",
    "PostgreSQL Requirements",
    "Transaction Requirements",
    "Idempotency Requirements",
    "Research Lifecycle Requirements",
    "Scheduler Requirements",
    "Worker Requirements",
    "Capacity Requirements",
    "Recovery Requirements",
    "gRPC Requirements",
    "Analytics Integration Requirements",
    "LLM Gateway Requirements",
    "Budget Requirements",
    "LLM Unknown Outcome Requirements",
    "LangGraph Requirements",
    "Evidence Requirements",
    "Answer Reviewer Requirements",
    "Analytical Accuracy",
    "Result Quality Requirements",
    "WatchRun Requirements",
    "Security Requirements",
    "Prompt Injection Requirements",
    "Observability Requirements",
    "Failure Handling Requirements",
    "Testing Strategy",
    "Test Environment Requirements",
    "Local Quality Gate Requirements",
    "Documentation Requirements",
    "MVP Readiness",
    "Production Readiness",
    "Acceptance Evidence",
    "Exceptions Policy",
    "Definition of Done",
)


@dataclass(frozen=True, slots=True)
class AcceptanceRequirement:
    """Описание требования из матрицы приёмки."""

    requirement_id: str

    description: str

    task_id: str

    verification: str

    expected_result: str

    status: str


def _read_document(file_path: Path) -> str:
    """Читает архитектурный документ."""

    assert file_path.is_file(), f"Документ не найден: {file_path}"

    content = file_path.read_text(
        encoding="utf-8",
    )

    assert content.strip(), f"Документ пуст: {file_path}"

    return content


def _parse_requirements(
    content: str,
) -> list[AcceptanceRequirement]:
    """Извлекает требования из Markdown-таблиц."""

    requirements: list[AcceptanceRequirement] = []

    for line in content.splitlines():
        normalized_line = line.strip()

        if not re.match(
            r"^\|\s*REQ-",
            normalized_line,
        ):
            continue

        columns = [column.strip() for column in normalized_line.strip("|").split("|")]

        assert len(columns) == 6, (
            f"Некорректная строка Acceptance Matrix: {normalized_line}"
        )

        requirements.append(
            AcceptanceRequirement(
                requirement_id=columns[0],
                description=columns[1],
                task_id=columns[2],
                verification=columns[3],
                expected_result=columns[4],
                status=columns[5],
            )
        )

    return requirements


@pytest.fixture(scope="module")
def definition_of_done() -> str:
    """Возвращает содержимое Definition of Done."""

    return _read_document(
        DEFINITION_OF_DONE_PATH,
    )


@pytest.fixture(scope="module")
def acceptance_matrix() -> str:
    """Возвращает содержимое Acceptance Matrix."""

    return _read_document(
        ACCEPTANCE_MATRIX_PATH,
    )


@pytest.fixture(scope="module")
def requirements(
    acceptance_matrix: str,
) -> list[AcceptanceRequirement]:
    """Возвращает требования матрицы приёмки."""

    return _parse_requirements(
        acceptance_matrix,
    )


def test_definition_of_done_exists():
    """Проверяет наличие основного документа."""

    assert DEFINITION_OF_DONE_PATH.is_file()


def test_acceptance_matrix_exists():
    """Проверяет наличие матрицы приёмки."""

    assert ACCEPTANCE_MATRIX_PATH.is_file()


@pytest.mark.parametrize(
    "section",
    REQUIRED_SECTIONS,
)
def test_required_definition_of_done_sections(
    definition_of_done: str,
    section: str,
):
    """Проверяет наличие обязательных разделов."""

    pattern = (
        rf"^##\s+(?:\d+\.\s+)?"
        rf"{re.escape(section)}\s*$"
    )

    assert re.search(
        pattern,
        definition_of_done,
        flags=re.MULTILINE,
    ), f"Отсутствует обязательный раздел: {section}"


def test_acceptance_requirements_exist(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет наличие критериев приёмки."""

    assert requirements


def test_requirement_ids_are_unique(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет уникальность идентификаторов."""

    requirement_ids = [requirement.requirement_id for requirement in requirements]

    assert len(requirement_ids) == len(set(requirement_ids))


def test_all_required_requirements_exist(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет полноту базовой матрицы приёмки."""

    actual_ids = {requirement.requirement_id for requirement in requirements}

    missing_ids = EXPECTED_REQUIREMENT_IDS - actual_ids

    assert not missing_ids, f"Отсутствуют требования: {sorted(missing_ids)}"


def test_requirement_ids_are_valid(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет формат идентификаторов требований."""

    invalid_ids = [
        requirement.requirement_id
        for requirement in requirements
        if not re.fullmatch(
            r"REQ-\d{3}",
            requirement.requirement_id,
        )
    ]

    assert not invalid_ids, f"Некорректные идентификаторы: {invalid_ids}"


def test_requirements_have_descriptions(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет наличие описаний требований."""

    missing_descriptions = [
        requirement.requirement_id
        for requirement in requirements
        if not requirement.description
    ]

    assert not missing_descriptions


def test_requirements_reference_existing_tasks(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет ссылки на задачи утверждённого плана."""

    invalid_tasks = [
        (
            requirement.requirement_id,
            requirement.task_id,
        )
        for requirement in requirements
        if requirement.task_id not in VALID_TASK_IDS
    ]

    assert not invalid_tasks, f"Неизвестные задачи: {invalid_tasks}"


def test_requirements_have_verification_methods(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет наличие способов проверки."""

    missing_verifications = [
        requirement.requirement_id
        for requirement in requirements
        if not requirement.verification
    ]

    assert not missing_verifications


def test_requirements_have_expected_results(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет наличие ожидаемых результатов."""

    missing_results = [
        requirement.requirement_id
        for requirement in requirements
        if not requirement.expected_result
    ]

    assert not missing_results


def test_requirement_statuses_are_valid(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет допустимость статусов приёмки."""

    invalid_statuses = [
        (
            requirement.requirement_id,
            requirement.status,
        )
        for requirement in requirements
        if requirement.status not in ALLOWED_STATUSES
    ]

    assert not invalid_statuses, f"Некорректные статусы: {invalid_statuses}"


def test_all_development_stages_are_covered(
    requirements: list[AcceptanceRequirement],
):
    """Проверяет покрытие всех этапов разработки."""

    actual_stages = {requirement.task_id.split("-")[0] for requirement in requirements}

    expected_stages = set(TASK_COUNTS)

    missing_stages = expected_stages - actual_stages

    assert not missing_stages, f"Отсутствуют этапы: {sorted(missing_stages)}"


def test_definition_of_done_references_matrix(
    definition_of_done: str,
):
    """Проверяет связь Definition of Done с матрицей."""

    assert "acceptance-matrix.md" in definition_of_done


def test_project_plan_contains_89_tasks():
    """Проверяет количество задач плана версии 1.1."""

    assert len(VALID_TASK_IDS) == 89


def test_acceptance_matrix_parser():
    """Проверяет извлечение требования из таблицы."""

    content = (
        "| REQ-001 | Domain boundaries | "
        "A-01 | Architecture test | "
        "No infrastructure imports | PLANNED |"
    )

    requirements = _parse_requirements(
        content,
    )

    assert len(requirements) == 1

    requirement = requirements[0]

    assert requirement.requirement_id == "REQ-001"

    assert requirement.description == "Domain boundaries"

    assert requirement.task_id == "A-01"

    assert requirement.verification == "Architecture test"

    assert requirement.expected_result == "No infrastructure imports"

    assert requirement.status == "PLANNED"


def test_acceptance_matrix_parser_rejects_invalid_row():
    """Проверяет обработку повреждённой строки."""

    with pytest.raises(
        AssertionError,
        match="Некорректная строка Acceptance Matrix",
    ):
        _parse_requirements("| REQ-001 | Invalid requirement |")
