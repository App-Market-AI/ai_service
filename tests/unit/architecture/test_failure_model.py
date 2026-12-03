import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

PROJECT_ROOT: Final = Path(__file__).resolve().parents[3]

ARCHITECTURE_ROOT: Final = PROJECT_ROOT / "docs" / "architecture"

FAILURE_MODEL_PATH: Final = ARCHITECTURE_ROOT / "failure-model.md"

FAILURE_MATRIX_PATH: Final = ARCHITECTURE_ROOT / "failure-test-matrix.md"

EXPECTED_SCENARIO_IDS: Final = frozenset(f"FM-{number:03d}" for number in range(1, 81))

ALLOWED_SCENARIO_STATUSES: Final = frozenset(
    {
        "PLANNED",
        "IMPLEMENTED",
    }
)

REQUIRED_MODEL_SECTIONS: Final = (
    "Error Classification",
    "Deadline Model",
    "PostgreSQL Failures",
    "Redis Failures",
    "Analytics Service Failures",
    "LLM Provider Failures",
    "Worker Failures",
    "Sweeper Failures",
    "LangGraph and Checkpoint Failures",
    "Evidence Failures",
    "Answer Reviewer Failures",
    "API Failures",
    "Cancellation",
    "WatchRun Failures",
    "Retry Ownership",
    "Timeout Configuration",
    "Observability",
    "Fault Test Matrix",
    "Definition of Done",
)


@dataclass(frozen=True, slots=True)
class FailureScenario:
    """Описание аварийного сценария из тестовой матрицы."""

    scenario_id: str

    description: str

    expected_result: str

    related_task: str

    status: str


def _read_document(
    file_path: Path,
) -> str:
    """Читает архитектурный документ."""

    assert file_path.is_file(), f"Документ не найден: {file_path}"

    content = file_path.read_text(
        encoding="utf-8",
    )

    assert content.strip(), f"Документ пуст: {file_path}"

    return content


def _parse_failure_scenarios(
    content: str,
) -> list[FailureScenario]:
    """Извлекает аварийные сценарии из Markdown-таблиц."""

    scenarios: list[FailureScenario] = []

    for line in content.splitlines():
        normalized_line = line.strip()

        if not re.match(
            r"^\|\s*FM-",
            normalized_line,
        ):
            continue

        columns = [column.strip() for column in normalized_line.strip("|").split("|")]

        assert len(columns) == 5, (
            f"Некорректная строка Failure Matrix: {normalized_line}"
        )

        scenarios.append(
            FailureScenario(
                scenario_id=columns[0],
                description=columns[1],
                expected_result=columns[2],
                related_task=columns[3],
                status=columns[4],
            )
        )

    return scenarios


@pytest.fixture(scope="module")
def failure_model() -> str:
    """Возвращает содержимое Failure Model."""

    return _read_document(
        FAILURE_MODEL_PATH,
    )


@pytest.fixture(scope="module")
def failure_matrix() -> str:
    """Возвращает содержимое Failure Test Matrix."""

    return _read_document(
        FAILURE_MATRIX_PATH,
    )


@pytest.fixture(scope="module")
def failure_scenarios(
    failure_matrix: str,
) -> list[FailureScenario]:
    """Возвращает все описанные аварийные сценарии."""

    return _parse_failure_scenarios(
        failure_matrix,
    )


def test_failure_model_exists():
    """Проверяет наличие основной модели отказов."""

    assert FAILURE_MODEL_PATH.is_file()


def test_failure_matrix_exists():
    """Проверяет наличие матрицы аварийных сценариев."""

    assert FAILURE_MATRIX_PATH.is_file()


@pytest.mark.parametrize(
    "section",
    REQUIRED_MODEL_SECTIONS,
)
def test_required_failure_model_sections(
    failure_model: str,
    section: str,
):
    """Проверяет наличие обязательных разделов документа."""

    pattern = (
        rf"^##\s+(?:\d+\.\s+)?"
        rf"{re.escape(section)}\s*$"
    )

    assert re.search(
        pattern,
        failure_model,
        flags=re.MULTILINE,
    ), f"Отсутствует обязательный раздел: {section}"


def test_failure_scenarios_exist(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет наличие аварийных сценариев."""

    assert failure_scenarios


def test_failure_scenario_ids_are_unique(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет уникальность идентификаторов сценариев."""

    scenario_ids = [scenario.scenario_id for scenario in failure_scenarios]

    assert len(scenario_ids) == len(set(scenario_ids))


def test_all_required_failure_scenarios_exist(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет полноту первоначальной матрицы отказов."""

    actual_ids = {scenario.scenario_id for scenario in failure_scenarios}

    missing_ids = EXPECTED_SCENARIO_IDS - actual_ids

    assert not missing_ids, f"Отсутствуют сценарии: {sorted(missing_ids)}"


def test_failure_scenario_ids_are_valid(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет формат идентификаторов сценариев."""

    invalid_ids = [
        scenario.scenario_id
        for scenario in failure_scenarios
        if not re.fullmatch(
            r"FM-\d{3}",
            scenario.scenario_id,
        )
    ]

    assert not invalid_ids, f"Некорректные ID: {invalid_ids}"


def test_failure_scenarios_have_descriptions(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет наличие описания каждого отказа."""

    missing_descriptions = [
        scenario.scenario_id
        for scenario in failure_scenarios
        if not scenario.description
    ]

    assert not missing_descriptions


def test_failure_scenarios_have_expected_results(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет наличие ожидаемого результата."""

    missing_results = [
        scenario.scenario_id
        for scenario in failure_scenarios
        if not scenario.expected_result
    ]

    assert not missing_results


def test_failure_scenarios_have_related_tasks(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет формат связанных задач разработки."""

    invalid_tasks = [
        (
            scenario.scenario_id,
            scenario.related_task,
        )
        for scenario in failure_scenarios
        if not re.fullmatch(
            r"[A-M]-\d{2}",
            scenario.related_task,
        )
    ]

    assert not invalid_tasks, f"Некорректные связанные задачи: {invalid_tasks}"


def test_failure_scenario_statuses_are_valid(
    failure_scenarios: list[FailureScenario],
):
    """Проверяет допустимость статусов сценариев."""

    invalid_statuses = [
        (
            scenario.scenario_id,
            scenario.status,
        )
        for scenario in failure_scenarios
        if scenario.status not in ALLOWED_SCENARIO_STATUSES
    ]

    assert not invalid_statuses, f"Некорректные статусы: {invalid_statuses}"


def test_failure_model_references_matrix(
    failure_model: str,
):
    """Проверяет связь модели отказов с тестовой матрицей."""

    assert "failure-test-matrix.md" in failure_model


def test_failure_matrix_parser():
    """Проверяет извлечение аварийного сценария."""

    content = "| FM-001 | PostgreSQL unavailable | UNAVAILABLE | D-06 | PLANNED |"

    scenarios = _parse_failure_scenarios(
        content,
    )

    assert len(scenarios) == 1

    scenario = scenarios[0]

    assert scenario.scenario_id == "FM-001"

    assert scenario.description == "PostgreSQL unavailable"

    assert scenario.expected_result == "UNAVAILABLE"

    assert scenario.related_task == "D-06"

    assert scenario.status == "PLANNED"


def test_failure_matrix_parser_rejects_invalid_row():
    """Проверяет отклонение повреждённой строки матрицы."""

    content = "| FM-001 | Invalid scenario |"

    with pytest.raises(
        AssertionError,
        match="Некорректная строка Failure Matrix",
    ):
        _parse_failure_scenarios(
            content,
        )
