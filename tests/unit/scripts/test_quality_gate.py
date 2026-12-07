import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.quality_gate import (
    StageResult,
    TestStatistics,
    build_stages,
    read_test_statistics,
    validate_statistics,
    write_report,
)


def test_read_test_statistics(
    tmp_path: Path,
) -> None:
    """Извлекает статистику из JUnit XML."""
    report_path = tmp_path / "report.xml"

    report_path.write_text(
        """
        <testsuites>
            <testsuite
                tests="10"
                failures="1"
                errors="1"
                skipped="2"
            />
        </testsuites>
        """,
        encoding="utf-8",
    )

    statistics = read_test_statistics(
        report_path,
    )

    assert statistics.tests == 10

    assert statistics.failures == 1

    assert statistics.errors == 1

    assert statistics.skipped == 2

    assert statistics.passed == 6


def test_read_multiple_test_suites(
    tmp_path: Path,
) -> None:
    """Объединяет статистику нескольких наборов тестов."""
    report_path = tmp_path / "report.xml"

    report_path.write_text(
        """
        <testsuites>
            <testsuite
                tests="10"
                failures="0"
                errors="0"
                skipped="0"
            />
            <testsuite
                tests="20"
                failures="0"
                errors="0"
                skipped="0"
            />
        </testsuites>
        """,
        encoding="utf-8",
    )

    statistics = read_test_statistics(
        report_path,
    )

    assert statistics.tests == 30

    assert statistics.passed == 30


def test_missing_test_report(
    tmp_path: Path,
) -> None:
    """Запрещает успешное завершение без JUnit Report."""
    with pytest.raises(
        RuntimeError,
        match="JUnit report is missing",
    ):
        read_test_statistics(
            tmp_path / "missing.xml",
        )


def test_empty_test_suite(
    tmp_path: Path,
) -> None:
    """Запрещает отчёт без набора тестов."""
    report_path = tmp_path / "report.xml"

    report_path.write_text(
        "<testsuites/>",
        encoding="utf-8",
    )

    with pytest.raises(
        RuntimeError,
        match="does not contain test suites",
    ):
        read_test_statistics(
            report_path,
        )


@pytest.mark.parametrize(
    ("statistics", "expected_error"),
    [
        (
            TestStatistics(
                tests=0,
                failures=0,
                errors=0,
                skipped=0,
            ),
            "No tests were executed",
        ),
        (
            TestStatistics(
                tests=10,
                failures=1,
                errors=0,
                skipped=0,
            ),
            "Failed tests",
        ),
        (
            TestStatistics(
                tests=10,
                failures=0,
                errors=1,
                skipped=0,
            ),
            "Test errors",
        ),
        (
            TestStatistics(
                tests=10,
                failures=0,
                errors=0,
                skipped=1,
            ),
            "Skipped tests are not allowed",
        ),
    ],
)
def test_validate_rejects_invalid_statistics(
    statistics: TestStatistics,
    expected_error: str,
) -> None:
    """Отклоняет неполное или неуспешное выполнение тестов."""
    with pytest.raises(
        RuntimeError,
        match=expected_error,
    ):
        validate_statistics(statistics)


def test_validate_successful_statistics() -> None:
    """Принимает полностью успешный тестовый набор."""
    validate_statistics(
        TestStatistics(
            tests=100,
            failures=0,
            errors=0,
            skipped=0,
        ),
    )


def test_quality_gate_stage_order(
    tmp_path: Path,
) -> None:
    """Проверяет последовательность обязательных стадий."""
    stages = build_stages(
        service_root=tmp_path / "ai_service",
        worker_root=tmp_path / "ai_worker",
    )

    assert tuple(stage.name for stage in stages) == (
        "ai_service_static",
        "ai_worker_static",
        "ai_service_unit",
        "ai_worker_unit",
        "ai_worker_integration",
        "ai_service_integration",
    )


def test_write_successful_report(
    tmp_path: Path,
) -> None:
    """Формирует успешный итоговый отчёт."""
    results = [
        StageResult(
            name="unit",
            success=True,
            duration_seconds=1,
            return_code=0,
            statistics=TestStatistics(
                tests=100,
                failures=0,
                errors=0,
                skipped=0,
            ),
        ),
    ]

    write_report(
        report_directory=tmp_path,
        results=results,
        started_at=datetime.now(UTC),
        duration_seconds=1,
        expected_stages=1,
    )

    report = json.loads(
        (tmp_path / "quality-gate.json").read_text(
            encoding="utf-8",
        ),
    )

    assert report["success"] is True

    assert report["tests"]["total"] == 100

    assert report["tests"]["passed"] == 100

    assert report["tests"]["failed"] == 0

    assert report["tests"]["skipped"] == 0


def test_write_incomplete_report(
    tmp_path: Path,
) -> None:
    """Не считает незавершённый Quality Gate успешным."""
    results = [
        StageResult(
            name="static",
            success=True,
            duration_seconds=1,
            return_code=0,
        ),
    ]

    write_report(
        report_directory=tmp_path,
        results=results,
        started_at=datetime.now(UTC),
        duration_seconds=1,
        expected_stages=6,
    )

    report = json.loads(
        (tmp_path / "quality-gate.json").read_text(
            encoding="utf-8",
        ),
    )

    assert report["success"] is False

    assert report["executed_stages"] == 1

    assert report["expected_stages"] == 6
