import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests.helpers.sweeper_subprocess import SweeperProcess


def test_read_logs_returns_empty_string_for_missing_file(
    tmp_path,
):
    """Возвращает пустой результат до создания файла логов."""
    process = SweeperProcess(
        process=MagicMock(),
        log_path=tmp_path / "missing.log",
    )

    assert process.read_logs() == ""


def test_read_logs_returns_existing_content(
    tmp_path,
):
    """Читает существующие структурированные логи."""
    path = tmp_path / "sweeper.log"

    path.write_text(
        '{"event":"sweeper_service_started"}\n',
        encoding="utf-8",
    )

    process = SweeperProcess(
        process=MagicMock(),
        log_path=path,
    )

    assert "sweeper_service_started" in process.read_logs()


@pytest.mark.asyncio
async def test_wait_log_event_accepts_existing_event(
    tmp_path,
):
    """Обнаруживает уже записанное событие запуска."""
    path = tmp_path / "sweeper.log"

    path.write_text(
        '{"event":"sweeper_service_started"}\n',
        encoding="utf-8",
    )

    process = SweeperProcess(
        process=MagicMock(
            returncode=None,
        ),
        log_path=path,
    )

    await process.wait_log_event(
        "sweeper_service_started",
    )


@pytest.mark.asyncio
async def test_wait_log_event_detects_process_failure(
    tmp_path,
):
    """Немедленно сообщает о завершении процесса до запуска."""
    path = tmp_path / "sweeper.log"

    path.write_text(
        '{"event":"sweeper_service_failed"}\n',
        encoding="utf-8",
    )

    process = SweeperProcess(
        process=MagicMock(
            returncode=1,
        ),
        log_path=path,
    )

    with pytest.raises(
        RuntimeError,
        match="Sweeper exited before event",
    ):
        await process.wait_log_event(
            "sweeper_service_started",
        )


@pytest.mark.asyncio
async def test_wait_log_event_has_bounded_timeout(
    tmp_path,
):
    """Не ожидает отсутствующее событие бесконечно."""
    process = SweeperProcess(
        process=MagicMock(
            returncode=None,
        ),
        log_path=tmp_path / "sweeper.log",
    )

    with pytest.raises(
        AssertionError,
        match="Sweeper event was not received",
    ):
        await process.wait_log_event(
            "missing_event",
            timeout_seconds=0.05,
        )


@pytest.mark.asyncio
async def test_close_ignores_finished_process(
    tmp_path,
):
    """Не отправляет сигналы уже завершённому процессу."""
    subprocess = MagicMock(
        returncode=0,
    )

    subprocess.wait = AsyncMock(
        return_value=0,
    )

    process = SweeperProcess(
        process=subprocess,
        log_path=tmp_path / "sweeper.log",
    )

    await process.close()

    subprocess.wait.assert_not_awaited()


@pytest.mark.asyncio
async def test_terminate_returns_existing_exit_code(
    tmp_path,
):
    """Возвращает код штатно завершившегося процесса."""
    subprocess = MagicMock(
        returncode=0,
    )

    subprocess.wait = AsyncMock(
        return_value=0,
    )

    process = SweeperProcess(
        process=subprocess,
        log_path=tmp_path / "sweeper.log",
    )

    async with asyncio.timeout(1):
        exit_code = await process.terminate()

    assert exit_code == 0
