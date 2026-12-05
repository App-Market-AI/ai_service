import re
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[3]

ADR_ROOT = PROJECT_ROOT / "docs" / "adr"

EXPECTED_ADR_IDS = {f"ADR-{number:03d}" for number in range(1, 19)}

REQUIRED_SECTIONS = (
    "Status",
    "Context",
    "Alternatives",
    "Decision",
    "Invariants",
    "Consequences",
    "Validation",
    "Related Tasks",
)

ALLOWED_STATUSES = {
    "Proposed",
    "Accepted",
    "Rejected",
    "Superseded",
}


def _get_adr_files() -> list[Path]:
    """Возвращает архитектурные решения проекта."""
    return sorted(
        ADR_ROOT.glob("ADR-*.md"),
    )


def _get_adr_id(file_path: Path) -> str:
    """Извлекает идентификатор ADR из имени файла."""
    match = re.match(
        r"^(ADR-\d{3})-",
        file_path.name,
    )

    assert match is not None, f"Некорректное имя ADR: {file_path.name}"

    return match.group(1)


def _get_adr_status(file_path: Path) -> str:
    """Получает текущий статус архитектурного решения."""
    content = file_path.read_text(
        encoding="utf-8",
    )

    match = re.search(
        r"^## Status\s*\n\s*(\w+)",
        content,
        flags=re.MULTILINE,
    )

    assert match is not None, f"ADR не содержит Status: {file_path.name}"

    return match.group(1)


def test_adr_directory_exists():
    """Проверяет наличие директории архитектурных решений."""
    assert ADR_ROOT.is_dir()


def test_adr_registry_exists():
    """Проверяет наличие общего реестра ADR."""
    assert (ADR_ROOT / "README.md").is_file()


def test_all_required_adr_documents_exist():
    """Проверяет наличие всех обязательных ADR."""
    actual_ids = {_get_adr_id(file_path) for file_path in _get_adr_files()}

    missing_ids = EXPECTED_ADR_IDS - actual_ids

    assert not missing_ids, f"Отсутствуют ADR: {sorted(missing_ids)}"


def test_adr_ids_are_unique():
    """Проверяет уникальность идентификаторов ADR."""
    adr_ids = [_get_adr_id(file_path) for file_path in _get_adr_files()]

    assert len(adr_ids) == len(set(adr_ids))


@pytest.mark.parametrize(
    "adr_id",
    sorted(EXPECTED_ADR_IDS),
)
def test_adr_contains_required_sections(
    adr_id: str,
):
    """Проверяет обязательную структуру документа."""
    files = list(
        ADR_ROOT.glob(f"{adr_id}-*.md"),
    )

    assert len(files) == 1

    content = files[0].read_text(
        encoding="utf-8",
    )

    for section in REQUIRED_SECTIONS:
        assert re.search(
            rf"^## {re.escape(section)}\s*$",
            content,
            flags=re.MULTILINE,
        ), f"{adr_id}: отсутствует раздел {section}"


@pytest.mark.parametrize(
    "adr_id",
    sorted(EXPECTED_ADR_IDS),
)
def test_adr_has_valid_status(
    adr_id: str,
):
    """Проверяет корректность статуса ADR."""
    files = list(
        ADR_ROOT.glob(f"{adr_id}-*.md"),
    )

    assert len(files) == 1

    status = _get_adr_status(files[0])

    assert status in ALLOWED_STATUSES, f"{adr_id}: неизвестный статус {status}"


def test_registry_references_all_documents():
    """Проверяет ссылки на ADR в общем реестре."""
    registry = (ADR_ROOT / "README.md").read_text(
        encoding="utf-8",
    )

    for file_path in _get_adr_files():
        assert f"]({file_path.name})" in registry, (
            f"В README отсутствует ссылка на {file_path.name}"
        )


def test_registry_status_matches_document():
    """Проверяет соответствие статусов ADR общему реестру."""
    registry = (ADR_ROOT / "README.md").read_text(
        encoding="utf-8",
    )

    for file_path in _get_adr_files():
        adr_id = _get_adr_id(file_path)
        actual_status = _get_adr_status(file_path)

        match = re.search(
            rf"^\|\s*{adr_id}\s*\|"
            rf"[^|\n]+\|\s*(\w+)\s*\|",
            registry,
            flags=re.MULTILINE,
        )

        assert match is not None, f"В реестре отсутствует статус {adr_id}"

        registry_status = match.group(1)

        assert registry_status == actual_status, (
            f"{adr_id}: документ={actual_status}, реестр={registry_status}"
        )


def test_control_execution_plane_decision_is_accepted():
    """Проверяет согласованный статус разделения сервисов."""
    path = ADR_ROOT / "ADR-018-control-execution-plane.md"

    assert path.is_file()

    assert _get_adr_status(path) == "Accepted"
