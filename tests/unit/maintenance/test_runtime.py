import asyncio
from unittest.mock import AsyncMock

import pytest

from src.application.schemas.maintenance import MaintenanceBatchResult
from src.maintenance.runtime import MaintenanceRuntime


def create_runtime(
    use_case: AsyncMock,
    *,
    batch_timeout_seconds: float = 0.2,
) -> MaintenanceRuntime:
    """Создаёт Maintenance Runtime с короткими тестовыми интервалами."""
    return MaintenanceRuntime(
        use_case=use_case,
        batch_size=10,
        polling_interval_seconds=0.01,
        error_delay_seconds=0.01,
        batch_timeout_seconds=batch_timeout_seconds,
    )


@pytest.mark.asyncio
async def test_runtime_processes_batch():
    """Выполняет Maintenance Batch с установленным ограничением."""
    use_case = AsyncMock()

    runtime = create_runtime(use_case)

    async def execute(*, batch_size: int):
        assert batch_size == 10

        runtime.request_stop()

        return MaintenanceBatchResult()

    use_case.execute.side_effect = execute

    async with asyncio.timeout(2):
        await runtime.run()

    use_case.execute.assert_awaited_once_with(
        batch_size=10,
    )

    assert runtime.running is False


@pytest.mark.asyncio
async def test_runtime_processes_multiple_batches():
    """Последовательно выполняет несколько проходов Maintenance."""
    use_case = AsyncMock()

    runtime = create_runtime(use_case)

    completed_batches = 0

    async def execute(*, batch_size: int):
        nonlocal completed_batches

        completed_batches += 1

        if completed_batches == 3:
            runtime.request_stop()

        return MaintenanceBatchResult(
            scanned=1,
            cancelled=1,
        )

    use_case.execute.side_effect = execute

    async with asyncio.timeout(2):
        await runtime.run()

    assert completed_batches == 3

    assert use_case.execute.await_count == 3

    assert runtime.running is False


@pytest.mark.asyncio
async def test_runtime_recovers_after_repository_error():
    """Продолжает обработку после временной ошибки Repository."""
    use_case = AsyncMock()

    runtime = create_runtime(use_case)

    attempts = 0

    async def execute(*, batch_size: int):
        nonlocal attempts

        attempts += 1

        if attempts == 1:
            raise RuntimeError(
                "Temporary database failure",
            )

        runtime.request_stop()

        return MaintenanceBatchResult()

    use_case.execute.side_effect = execute

    async with asyncio.timeout(2):
        await runtime.run()

    assert attempts == 2

    assert runtime.running is False


@pytest.mark.asyncio
async def test_runtime_recovers_after_batch_timeout():
    """Отменяет зависший batch и продолжает следующий проход."""
    use_case = AsyncMock()

    runtime = create_runtime(
        use_case,
        batch_timeout_seconds=0.05,
    )

    attempts = 0

    cancelled = asyncio.Event()

    async def execute(*, batch_size: int):
        nonlocal attempts

        attempts += 1

        if attempts == 1:
            try:
                await asyncio.Event().wait()

            except asyncio.CancelledError:
                cancelled.set()

                raise

        runtime.request_stop()

        return MaintenanceBatchResult()

    use_case.execute.side_effect = execute

    async with asyncio.timeout(2):
        await runtime.run()

    assert cancelled.is_set()

    assert attempts == 2

    assert runtime.running is False


@pytest.mark.asyncio
async def test_runtime_waits_for_current_batch_on_stop():
    """Завершает текущий batch перед штатной остановкой."""
    use_case = AsyncMock()

    runtime = create_runtime(
        use_case,
        batch_timeout_seconds=1.0,
    )

    started = asyncio.Event()

    release = asyncio.Event()

    completed = asyncio.Event()

    async def execute(*, batch_size: int):
        started.set()

        await release.wait()

        completed.set()

        return MaintenanceBatchResult()

    use_case.execute.side_effect = execute

    task = asyncio.create_task(
        runtime.run(),
    )

    try:
        async with asyncio.timeout(2):
            await started.wait()

            assert runtime.running is True

            runtime.request_stop()

            assert not task.done()

            release.set()

            await task

        assert completed.is_set()

        assert use_case.execute.await_count == 1

        assert runtime.running is False

    finally:
        runtime.request_stop()

        if not task.done():
            task.cancel()

        await asyncio.gather(
            task,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_runtime_rejects_concurrent_start():
    """Запрещает конкурентный запуск одного Runtime."""
    use_case = AsyncMock()

    runtime = create_runtime(
        use_case,
        batch_timeout_seconds=1.0,
    )

    started = asyncio.Event()

    release = asyncio.Event()

    async def execute(*, batch_size: int):
        started.set()

        await release.wait()

        return MaintenanceBatchResult()

    use_case.execute.side_effect = execute

    task = asyncio.create_task(
        runtime.run(),
    )

    try:
        async with asyncio.timeout(2):
            await started.wait()

            with pytest.raises(
                RuntimeError,
                match="already running",
            ):
                await runtime.run()

            runtime.request_stop()

            release.set()

            await task

    finally:
        runtime.request_stop()

        if not task.done():
            task.cancel()

        await asyncio.gather(
            task,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_runtime_does_not_start_after_stop_requested():
    """Не выполняет batch при предварительном запросе остановки."""
    use_case = AsyncMock()

    runtime = create_runtime(use_case)

    runtime.request_stop()

    async with asyncio.timeout(2):
        await runtime.run()

    use_case.execute.assert_not_awaited()

    assert runtime.running is False


@pytest.mark.parametrize(
    "batch_size",
    [
        0,
        -1,
        1001,
        True,
        3.5,
    ],
)
def test_runtime_rejects_invalid_batch_size(
    batch_size,
):
    """Отклоняет некорректное ограничение размера batch."""
    with pytest.raises(
        ValueError,
        match="Invalid batch size",
    ):
        MaintenanceRuntime(
            use_case=AsyncMock(),
            batch_size=batch_size,
        )


@pytest.mark.parametrize(
    "field",
    [
        "polling_interval_seconds",
        "error_delay_seconds",
        "batch_timeout_seconds",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        0.0,
        -1.0,
        float("nan"),
        float("inf"),
    ],
)
def test_runtime_rejects_invalid_intervals(
    field,
    value,
):
    """Отклоняет некорректные временные ограничения."""
    kwargs = {
        field: value,
    }

    with pytest.raises(
        ValueError,
        match="Invalid maintenance interval",
    ):
        MaintenanceRuntime(
            use_case=AsyncMock(),
            **kwargs,
        )
