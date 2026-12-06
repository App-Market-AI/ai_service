import asyncio

import pytest

from src.worker.concurrency import (
    ConcurrencyLimiter,
)


def test_concurrency_initial_state():
    """Проверяет начальное состояние локальных слотов."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    assert limiter.max_concurrent == 5

    assert limiter.acquired == 0

    assert limiter.available == 5

    assert not limiter.is_full


@pytest.mark.parametrize(
    "value",
    [
        0,
        -1,
        True,
        False,
        None,
        1.5,
        "5",
    ],
)
def test_invalid_concurrency_limit(value):
    """Отклоняет некорректные ограничения конкурентности."""
    with pytest.raises(ValueError):
        ConcurrencyLimiter(
            max_concurrent=value,
        )


@pytest.mark.asyncio
async def test_concurrency_respects_maximum():
    """Не резервирует больше установленного лимита."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    count = await limiter.try_acquire(
        max_n=100,
    )

    assert count == 5

    assert limiter.acquired == 5

    assert limiter.available == 0

    assert limiter.is_full

    limiter.release(5)

    assert limiter.acquired == 0


@pytest.mark.asyncio
async def test_concurrency_partial_reservation():
    """Резервирует только оставшиеся свободные слоты."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    first = await limiter.try_acquire(
        max_n=3,
    )

    second = await limiter.try_acquire(
        max_n=5,
    )

    assert first == 3

    assert second == 2

    assert limiter.acquired == 5

    limiter.release(5)


@pytest.mark.asyncio
async def test_full_concurrency_returns_zero():
    """Не ожидает освобождения слотов при заполненном лимите."""
    limiter = ConcurrencyLimiter(
        max_concurrent=2,
    )

    await limiter.try_acquire(
        max_n=2,
    )

    count = await limiter.try_acquire(
        max_n=1,
    )

    assert count == 0

    limiter.release(2)


@pytest.mark.asyncio
async def test_concurrent_reservations():
    """Не превышает лимит при конкурентном резервировании."""
    limiter = ConcurrencyLimiter(
        max_concurrent=10,
    )

    reservations = await asyncio.gather(
        *(
            limiter.try_acquire(
                max_n=3,
            )
            for _ in range(20)
        )
    )

    assert sum(reservations) == 10

    assert limiter.acquired == 10

    assert limiter.available == 0

    limiter.release(10)


@pytest.mark.asyncio
async def test_batch_releases_unused_slots():
    """Освобождает слоты, не использованные командой Claim."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    async with limiter.reserve_batch(
        max_n=5,
    ) as reservation:
        assert reservation.remaining == 5

        first = reservation.transfer()

        second = reservation.transfer()

        assert reservation.remaining == 3

    assert limiter.acquired == 2

    assert limiter.available == 3

    first.release()

    second.release()

    assert limiter.acquired == 0

    assert limiter.available == 5


@pytest.mark.asyncio
async def test_batch_releases_slots_on_error():
    """Освобождает зарезервированные слоты при ошибке Claim."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    with pytest.raises(
        RuntimeError,
        match="Claim failed",
    ):
        async with limiter.reserve_batch(
            max_n=5,
        ):
            raise RuntimeError(
                "Claim failed",
            )

    assert limiter.acquired == 0

    assert limiter.available == 5


@pytest.mark.asyncio
async def test_batch_releases_slots_on_cancellation():
    """Освобождает слоты при отмене команды Claim."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    started = asyncio.Event()

    async def claim():
        async with limiter.reserve_batch(
            max_n=5,
        ):
            started.set()

            await asyncio.Event().wait()

    task = asyncio.create_task(claim())

    await started.wait()

    assert limiter.acquired == 5

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert limiter.acquired == 0

    assert limiter.available == 5


@pytest.mark.asyncio
async def test_execution_releases_slot_on_success():
    """Освобождает слот после успешного исследования."""
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
    )

    async def execute():
        return "completed"

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

    assert limiter.available == 0

    result = await slot.execute(
        execute,
    )

    assert result == "completed"

    assert slot.released

    assert limiter.available == 1


@pytest.mark.asyncio
async def test_execution_releases_slot_on_error():
    """Освобождает слот после исключения исследования."""
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
    )

    async def execute():
        raise RuntimeError(
            "Execution failed",
        )

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

    with pytest.raises(
        RuntimeError,
        match="Execution failed",
    ):
        await slot.execute(
            execute,
        )

    assert slot.released

    assert limiter.available == 1


@pytest.mark.asyncio
async def test_execution_releases_slot_on_cancellation():
    """Освобождает слот после отмены исследования."""
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
    )

    started = asyncio.Event()

    async def execute():
        started.set()

        await asyncio.Event().wait()

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

    task = slot.create_task(execute)

    await started.wait()

    assert limiter.available == 0

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert slot.released

    assert limiter.available == 1


@pytest.mark.asyncio
async def test_execution_cancelled_before_start():
    """Не допускает утечки слота при ранней отмене Task."""
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
    )

    started = False

    async def execute():
        nonlocal started

        started = True

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

    task = slot.create_task(execute)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    await asyncio.sleep(0)

    assert not started

    assert slot.released

    assert limiter.available == 1


@pytest.mark.asyncio
async def test_execution_slot_release_is_idempotent():
    """Не освобождает один слот повторно."""
    limiter = ConcurrencyLimiter(
        max_concurrent=2,
    )

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

    slot.release()

    slot.release()

    slot.release()

    assert limiter.acquired == 0

    assert limiter.available == 2


@pytest.mark.asyncio
async def test_execution_slot_cannot_start_twice():
    """Запрещает выполнение двух исследований в одном слоте."""
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
    )

    async def execute():
        await asyncio.Event().wait()

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

    task = slot.create_task(execute)

    try:
        with pytest.raises(
            RuntimeError,
            match="already been started",
        ):
            slot.create_task(execute)

    finally:
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

    assert limiter.available == 1


def test_cannot_release_unreserved_slots():
    """Запрещает ошибочное увеличение локальной Capacity."""
    limiter = ConcurrencyLimiter(
        max_concurrent=5,
    )

    with pytest.raises(
        RuntimeError,
        match="Cannot release unreserved slots",
    ):
        limiter.release()

    assert limiter.available == 5


@pytest.mark.asyncio
async def test_batch_cannot_transfer_extra_slots():
    """Запрещает запуск исследований сверх резервирования."""
    limiter = ConcurrencyLimiter(
        max_concurrent=1,
    )

    async with limiter.reserve_batch(
        max_n=1,
    ) as reservation:
        slot = reservation.transfer()

        try:
            with pytest.raises(
                RuntimeError,
                match="No reserved slots available",
            ):
                reservation.transfer()

        finally:
            slot.release()

    assert limiter.available == 1
