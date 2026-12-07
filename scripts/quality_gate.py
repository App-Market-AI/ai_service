"""Оркестратор комплексной проверки Execution Plane."""

import argparse
import json
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class TestStatistics:
    """Содержит результаты выполнения pytest."""

    tests: int

    failures: int

    errors: int

    skipped: int

    @property
    def passed(self) -> int:
        """Возвращает количество успешно выполненных тестов."""
        return self.tests - self.failures - self.errors - self.skipped


@dataclass(frozen=True, slots=True)
class QualityStage:
    """Описывает отдельную стадию Quality Gate."""

    name: str

    project: Path

    target: str

    report_name: str | None = None


@dataclass(frozen=True, slots=True)
class StageResult:
    """Содержит результат выполнения стадии."""

    name: str

    success: bool

    duration_seconds: float

    return_code: int

    statistics: TestStatistics | None = None

    error: str | None = None


def create_environment() -> dict[str, str]:
    """Создаёт окружение без привязки к чужому Poetry Environment."""
    environment = os.environ.copy()

    for variable in (
        "VIRTUAL_ENV",
        "CONDA_PREFIX",
        "CONDA_DEFAULT_ENV",
        "PYTHONPATH",
        "PYTHONHOME",
        "POETRY_ACTIVE",
    ):
        environment.pop(variable, None)

    environment["PYTHONUNBUFFERED"] = "1"

    return environment


def resolve_worker_python(
    *,
    worker_root: Path,
    environment: dict[str, str],
) -> Path:
    """Определяет Python-интерпретатор AI Worker."""
    result = subprocess.run(
        ["poetry", "env", "info", "--executable"],
        cwd=worker_root,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )

    executable = Path(
        result.stdout.strip(),
    ).absolute()

    if not executable.is_file():
        raise RuntimeError(
            f"AI Worker Python executable is missing: {executable}",
        )

    return executable


def read_test_statistics(
    report_path: Path,
) -> TestStatistics:
    """Извлекает итоговую статистику из JUnit XML."""
    if not report_path.is_file():
        raise RuntimeError(
            f"JUnit report is missing: {report_path}",
        )

    root = ET.parse(report_path).getroot()

    if root.tag == "testsuite":
        suites = [root]

    elif root.tag == "testsuites":
        suites = root.findall("testsuite")

    else:
        raise RuntimeError(
            f"Unexpected JUnit report root: {root.tag}",
        )

    if not suites:
        raise RuntimeError(
            "JUnit report does not contain test suites",
        )

    return TestStatistics(
        tests=sum(int(suite.get("tests", "0")) for suite in suites),
        failures=sum(int(suite.get("failures", "0")) for suite in suites),
        errors=sum(int(suite.get("errors", "0")) for suite in suites),
        skipped=sum(int(suite.get("skipped", "0")) for suite in suites),
    )


def validate_statistics(
    statistics: TestStatistics,
) -> None:
    """Проверяет выполнение всех обязательных тестов."""
    if statistics.tests <= 0:
        raise RuntimeError(
            "No tests were executed",
        )

    if statistics.failures:
        raise RuntimeError(
            f"Failed tests: {statistics.failures}",
        )

    if statistics.errors:
        raise RuntimeError(
            f"Test errors: {statistics.errors}",
        )

    if statistics.skipped:
        raise RuntimeError(
            f"Skipped tests are not allowed: {statistics.skipped}",
        )


def execute_stage(
    *,
    stage: QualityStage,
    report_directory: Path,
    environment: dict[str, str],
) -> StageResult:
    """Выполняет стадию и проверяет результаты."""
    print(
        f"\n{'=' * 70}\nQuality Gate: {stage.name}\n{'=' * 70}",
        flush=True,
    )

    started_at = time.monotonic()

    statistics = None

    report_path = None

    command = [
        "make",
        "--no-print-directory",
        "-j1",
        stage.target,
    ]

    if stage.report_name is not None:
        report_path = report_directory / stage.report_name

        report_path.unlink(
            missing_ok=True,
        )

        command.append(
            f"PYTEST_EXTRA_ARGS=--junitxml='{report_path}'",
        )

    try:
        process = subprocess.run(
            command,
            cwd=stage.project,
            env=environment,
            check=False,
        )

        return_code = process.returncode

        if report_path is not None:
            if report_path.is_file():
                statistics = read_test_statistics(
                    report_path,
                )

            elif return_code == 0:
                raise RuntimeError(
                    f"Missing test report: {report_path}",
                )

        if return_code != 0:
            return StageResult(
                name=stage.name,
                success=False,
                duration_seconds=round(
                    time.monotonic() - started_at,
                    3,
                ),
                return_code=return_code,
                statistics=statistics,
                error="Make target execution failed",
            )

        if statistics is not None:
            validate_statistics(statistics)

        return StageResult(
            name=stage.name,
            success=True,
            duration_seconds=round(
                time.monotonic() - started_at,
                3,
            ),
            return_code=0,
            statistics=statistics,
        )

    except (
        RuntimeError,
        OSError,
        ValueError,
        ET.ParseError,
    ) as error:
        return StageResult(
            name=stage.name,
            success=False,
            duration_seconds=round(
                time.monotonic() - started_at,
                3,
            ),
            return_code=1,
            statistics=statistics,
            error=str(error),
        )


def build_stages(
    *,
    service_root: Path,
    worker_root: Path,
) -> tuple[QualityStage, ...]:
    """Формирует последовательность обязательных проверок."""
    return (
        QualityStage(
            name="ai_service_static",
            project=service_root,
            target="quality-gate-static",
        ),
        QualityStage(
            name="ai_worker_static",
            project=worker_root,
            target="quality-gate-static",
        ),
        QualityStage(
            name="ai_service_unit",
            project=service_root,
            target="test-unit",
            report_name="ai-service-unit.xml",
        ),
        QualityStage(
            name="ai_worker_unit",
            project=worker_root,
            target="test-unit",
            report_name="ai-worker-unit.xml",
        ),
        QualityStage(
            name="ai_worker_integration",
            project=worker_root,
            target="test-integration",
            report_name="ai-worker-integration.xml",
        ),
        QualityStage(
            name="ai_service_integration",
            project=service_root,
            target="test-integration",
            report_name="ai-service-integration.xml",
        ),
    )


def write_report(
    *,
    report_directory: Path,
    results: list[StageResult],
    started_at: datetime,
    duration_seconds: float,
    expected_stages: int,
) -> None:
    """Сохраняет машиночитаемый итоговый отчёт."""
    success = len(results) == expected_stages and all(
        result.success for result in results
    )

    statistics = [
        result.statistics for result in results if result.statistics is not None
    ]

    report = {
        "success": success,
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "duration_seconds": round(
            duration_seconds,
            3,
        ),
        "expected_stages": expected_stages,
        "executed_stages": len(results),
        "tests": {
            "total": sum(item.tests for item in statistics),
            "passed": sum(item.passed for item in statistics),
            "failed": sum(item.failures for item in statistics),
            "errors": sum(item.errors for item in statistics),
            "skipped": sum(item.skipped for item in statistics),
        },
        "stages": [asdict(result) for result in results],
    }

    report_path = report_directory / "quality-gate.json"

    report_path.write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def print_summary(
    results: list[StageResult],
) -> None:
    """Выводит итоговую таблицу выполненных проверок."""
    print(
        f"\n{'=' * 70}\nQUALITY GATE SUMMARY\n{'=' * 70}",
    )

    for result in results:
        status = "PASSED" if result.success else "FAILED"

        print(
            f"{result.name:<30}{status:<10}{result.duration_seconds:>10.3f}s",
        )

        if result.statistics is not None:
            statistics = result.statistics

            print(
                f"  tests={statistics.tests} "
                f"passed={statistics.passed} "
                f"failed={statistics.failures} "
                f"errors={statistics.errors} "
                f"skipped={statistics.skipped}",
            )

        if result.error:
            print(
                f"  error={result.error}",
            )


def parse_arguments() -> argparse.Namespace:
    """Получает параметры запуска Quality Gate."""
    service_root = Path(__file__).resolve().parents[1]

    parser = argparse.ArgumentParser(
        description="AppMarketAI Execution Plane Quality Gate",
    )

    parser.add_argument(
        "--service-root",
        type=Path,
        default=service_root,
    )

    parser.add_argument(
        "--worker-root",
        type=Path,
        default=service_root.parent / "ai_worker",
    )

    parser.add_argument(
        "--report-directory",
        type=Path,
        default=(service_root / "reports" / "execution-quality-gate"),
    )

    return parser.parse_args()


def main() -> int:
    """Запускает комплексную проверку обоих сервисов."""
    arguments = parse_arguments()

    service_root = arguments.service_root.resolve()

    worker_root = arguments.worker_root.resolve()

    report_directory = arguments.report_directory.resolve()

    for project in (
        service_root,
        worker_root,
    ):
        if not (project / "Makefile").is_file():
            print(
                f"Project Makefile is missing: {project}",
                file=sys.stderr,
            )

            return 1

    report_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    environment = create_environment()

    try:
        worker_python = resolve_worker_python(
            worker_root=worker_root,
            environment=environment,
        )

    except (
        RuntimeError,
        OSError,
        subprocess.CalledProcessError,
    ) as error:
        print(
            f"Unable to resolve AI Worker Python: {error}",
            file=sys.stderr,
        )

        return 1

    environment.update(
        {
            "AI_WORKER_PROJECT_PATH": str(worker_root),
            "AI_WORKER_PYTHON": str(worker_python),
        },
    )

    stages = build_stages(
        service_root=service_root,
        worker_root=worker_root,
    )

    started_at = datetime.now(UTC)

    started_monotonic = time.monotonic()

    results: list[StageResult] = []

    for stage in stages:
        result = execute_stage(
            stage=stage,
            report_directory=report_directory,
            environment=environment,
        )

        results.append(result)

        if not result.success:
            break

    write_report(
        report_directory=report_directory,
        results=results,
        started_at=started_at,
        duration_seconds=(time.monotonic() - started_monotonic),
        expected_stages=len(stages),
    )

    print_summary(results)

    print(
        f"\nReports: {report_directory}",
    )

    if len(results) != len(stages) or not all(result.success for result in results):
        print("\nQUALITY GATE FAILED")

        return 1

    print("\nQUALITY GATE PASSED")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
